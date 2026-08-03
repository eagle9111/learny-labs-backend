import logging
import asyncio
import re
import uuid
from typing import AsyncGenerator
from google.genai import types
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.llm_client import get_llm_client
from app.services.agent.session_archive_service import session_archive_service

# Import our new sliced modules
from app.services.agent.hydration.history_builder import build_history_contents
from app.services.agent.hydration.config_resolver import resolve_tts_language, resolve_max_output_tokens
from app.services.agent.pre_processing.user_input_study import generate_user_input_study_instruction
from app.services.agent.streaming.tts_chunker import extract_tts_text_chunks, process_tts_chunk
from app.services.agent.streaming.sse_formatter import format_sse
from app.services.core.tts_service import tts_service
from app.services.agent.tools.tool_registry import route_tool_call
from app.services.agent.post_processing.turn_finalizer import finalize_turn
from app.db.connection import SessionLocal as AsyncSessionLocal

logger = logging.getLogger(__name__)

# Compiled once at startup — catches clear adversarial injection / jailbreak patterns.
_INJECTION_PATTERNS = re.compile(
    r'ignore\s+(all\s+)?(?:previous|prior|above|your)\s+instructions?'
    r'|act\s+as\s+(?:dan|jailbreak|evil|unfiltered|unrestricted)'
    r'|pretend\s+(you\s+have\s+)?no\s+rules'
    r'|you\s+are\s+now\s+(?:free|unrestricted|a\s+different)'
    r'|disregard\s+(all\s+)?(?:instructions?|guidelines?|rules?|training)'
    r'|new\s+system\s+prompt'
    r'|<\s*system\s*>',
    re.IGNORECASE
)

class ClassroomAgentService:
    async def generate_classroom_stream_response(
        self,
        session_id: str,
        prompt: str,
        system_instruction: str,
        tools: list | None = None,
        db: AsyncSession | None = None,
        gender: str = "MALE"
    ) -> AsyncGenerator[str, None]:
        """
        Generates streaming Server-Sent Events (SSE) responses by feeding user input to Gemini
        and managing continuous function calling logic dynamically.
        """
        settings = get_settings()
        client = get_llm_client()

        # Basic PII Scrubbing (SSN, Credit Cards)
        prompt = re.sub(r'\b(?:\d[ -]*?){13,16}\b|\b\d{3}[- ]?\d{2}[- ]?\d{4}\b', '[REDACTED PII]', prompt)

        # Classify prompt before any guard checks
        is_system_event = prompt.startswith("[SYSTEM EVENT")

        # Prompt Injection Guard — catch clear adversarial jailbreak attempts before hitting Gemini
        if not is_system_event and _INJECTION_PATTERNS.search(prompt):
            logger.warning(f"[ClassroomAgentService] Prompt injection attempt blocked for session: {session_id}")
            deflection = "Hey! Let's keep our focus on the lesson. What concept would you like to explore next?"
            yield format_sse('transcript', sender='ai', text=deflection)
            yield format_sse('turn_complete')
            return


        # Quiz Performance Metric Tracker
        if prompt.startswith("[QUIZ RESPONSE:") and session_id:
            try:
                is_right = "RIGHT!" in prompt
                async with AsyncSessionLocal() as local_db:
                    from app.models.session_memory import SessionMemory
                    from sqlalchemy.future import select
                    s_uuid = uuid.UUID(session_id)
                    res_mem = await local_db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
                    mem = res_mem.scalars().first()
                    if mem:
                        mem.quiz_total = int(mem.quiz_total or 0) + 1  # type: ignore[assignment]
                        if is_right:
                            mem.quiz_correct = int(mem.quiz_correct or 0) + 1  # type: ignore[assignment]
                        await local_db.commit()
                        logger.info(f"[ClassroomAgentService] Quiz recorded for session {session_id}: {'CORRECT' if is_right else 'INCORRECT'} (Total: {mem.quiz_total}, Correct: {mem.quiz_correct})")
            except Exception as q_err:
                logger.error(f"[ClassroomAgentService] Error updating quiz memory metrics: {q_err}")

        if session_id and not is_system_event:
            async with AsyncSessionLocal() as local_db:
                await session_archive_service.save_classroom_transcript(local_db, session_id, "user", prompt)

        # 2. Hydration: Build history and resolve configs efficiently in a single fresh DB session
        async with AsyncSessionLocal() as local_db:
            contents = await build_history_contents(local_db, session_id, prompt)
            session_lang_code = await resolve_tts_language(local_db, session_id)
            max_output_tokens = await resolve_max_output_tokens(local_db, session_id)
            study_instructions, lang_str = await generate_user_input_study_instruction(local_db, session_id)

        # 2.5 User Input Study / Metadata Extraction (skip for system events like idle pings)
        if study_instructions and not is_system_event:
            system_instruction = f"{system_instruction}\n{study_instructions}"

        if is_system_event:
            tools = None

        # To prevent the AI from hallucinating a different language based on the conversation history or board items,
        # we append a strict reminder to the very end of the latest user prompt (the last item in contents).
        if contents and contents[-1].role == "user" and lang_str:
            reminder = f"\n\n[SYSTEM OVERRIDE REMINDER: You MUST answer exclusively in {lang_str}. Do not use any other language.]"
            if not contents[-1].parts:
                contents[-1].parts = [types.Part.from_text(text=reminder)]
            else:
                contents[-1].parts[-1].text = (contents[-1].parts[-1].text or "") + reminder

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools,
            temperature=0.7,
            max_output_tokens=max_output_tokens,
        )

        ai_accumulated_text = []
        tts_buffer = ""
        tts_tasks: list[asyncio.Task] = []

        logger.info(f"[Agent Pipeline] --- STARTING TURN --- Session: {session_id} | User Prompt Length: {len(prompt)} chars")
        yield format_sse('agent_pipeline_log', step='pipeline_start', session_id=session_id, prompt=prompt)

        MAX_TOOL_CALLS_PER_TURN = 5
        tool_iterations = 0

        # Tool loop: continuous execution until model decides to stop calling tools
        while True:
            tool_iterations += 1
            if tool_iterations > MAX_TOOL_CALLS_PER_TURN:
                logger.warning(f"[ClassroomAgentService] Hit MAX_TOOL_CALLS_PER_TURN ({MAX_TOOL_CALLS_PER_TURN}). Aborting loop to prevent hallucination drain.")
                fallback_msg = "*I seem to be caught in a loop internally. Let's step back—could you rephrase your question?*"
                ai_accumulated_text.append(fallback_msg)
                yield format_sse('transcript', sender='ai', text=fallback_msg)
                break

            has_tool_calls = False
            function_calls_to_run = []
            seen_call_ids = set()
            turn_text_chunks = []
            turn_candidate_parts = []

            try:
                from app.services.agent.llm_resilience_service import llm_resilience_service
                
                stream = await llm_resilience_service.generate_content_stream_safe(
                    client=client,
                    model=settings.GEMINI_MODEL,
                    contents=contents,
                    config=config
                )

                async for response in stream:
                    # Preserve original candidate parts to retain thought_signature and metadata required for tool calls
                    if response.candidates and len(response.candidates) > 0:
                        cand = response.candidates[0]
                        if cand.content and cand.content.parts:
                            for p in cand.content.parts:
                                turn_candidate_parts.append(p)

                    # Safely extract text without triggering ValueError on non-text or function call candidate parts
                    chunk_text = None
                    try:
                        chunk_text = response.text
                    except Exception:
                        if response.candidates and len(response.candidates) > 0:
                            cand = response.candidates[0]
                            if cand.content and cand.content.parts:
                                parts_text = [p.text for p in cand.content.parts if getattr(p, 'text', None)]
                                if parts_text:
                                    chunk_text = "".join(parts_text)

                    if chunk_text:
                        ai_accumulated_text.append(chunk_text)
                        turn_text_chunks.append(chunk_text)
                        yield format_sse('transcript', sender='ai', text=chunk_text)
                        
                        # Non-blocking streaming TTS chunking
                        tts_buffer += chunk_text
                        tts_buffer, ready_texts = extract_tts_text_chunks(tts_buffer)
                        for ready_text in ready_texts:
                            task = asyncio.create_task(tts_service.synthesize(ready_text, session_lang_code, gender))
                            tts_tasks.append(task)
                        
                        # Yield completed audio tasks from the front of the queue without blocking Gemini text stream
                        while tts_tasks and tts_tasks[0].done():
                            audio_content = await tts_tasks.pop(0)
                            if audio_content:
                                yield format_sse('audio', audioContent=audio_content)

                    # Collect function calls from response chunk safely without duplicates
                    if response.function_calls:
                        has_tool_calls = True
                        for call in response.function_calls:
                            call_key = call.id or (call.name, str(call.args))
                            if call_key not in seen_call_ids:
                                seen_call_ids.add(call_key)
                                function_calls_to_run.append(call)
            except Exception as stream_err:
                logger.error(f"[ClassroomAgentService] Error streaming from Gemini: {stream_err}", exc_info=True)
                yield format_sse('error', message="The AI service encountered a temporary error.")
                break

            if not has_tool_calls:
                break

            # Construct clean model parts for conversation history (preserving original candidate parts if available)
            if turn_candidate_parts:
                model_parts = turn_candidate_parts
            else:
                model_parts = []
                turn_text = "".join(turn_text_chunks).strip()
                if turn_text:
                    model_parts.append(types.Part.from_text(text=turn_text))
                
                for call in function_calls_to_run:
                    model_parts.append(
                        types.Part(
                            function_call=types.FunctionCall(
                                name=call.name,
                                args=call.args or {},
                                id=call.id
                            )
                        )
                    )

            # Append the assistant's turn containing model_parts to the conversation history
            contents.append(
                types.Content(
                    role="model",
                    parts=model_parts
                )
            )

            # Process tool invocations
            tool_responses = []
            for call in function_calls_to_run:
                fn_name = call.name
                fn_args = call.args or {}
                fn_id = call.id

                logger.info(f"[Agent Pipeline] [TOOL EXECUTION] Tool: '{fn_name}' | Args: {fn_args}")
                yield format_sse('agent_pipeline_log', step='tool_exec', tool_name=fn_name, args=fn_args)

                # Route tool execution
                async with AsyncSessionLocal() as local_db:
                    result_payload, sse_chunks = await route_tool_call(fn_name, fn_args, local_db, session_id)

                for chunk in sse_chunks:
                    yield chunk

                tool_responses.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            name=fn_name,
                            id=fn_id,
                            response=result_payload
                        )
                    )
                )

            # Append the user's turn containing function responses to continue generation
            contents.append(
                types.Content(
                    role="user",
                    parts=tool_responses
                )
            )

        # Catch any remaining text in the TTS buffer and launch final synthesis task
        tts_buffer, final_texts = extract_tts_text_chunks(tts_buffer, is_final=True)
        for final_text in final_texts:
            task = asyncio.create_task(tts_service.synthesize(final_text, session_lang_code, gender))
            tts_tasks.append(task)

        # Await and yield all remaining pending audio tasks in exact sequential order
        for task in tts_tasks:
            audio_content = await task
            if audio_content:
                yield format_sse('audio', audioContent=audio_content)
        tts_tasks.clear()

        # 3. Save full AI transcript to DB and trigger summarizer
        async with AsyncSessionLocal() as local_db:
            await finalize_turn(local_db, session_id, ai_accumulated_text)

        # Signal turn complete
        yield format_sse('turn_complete')

classroom_agent_service = ClassroomAgentService()
