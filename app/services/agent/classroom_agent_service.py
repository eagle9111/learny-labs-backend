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
from app.services.agent.streaming.tts_chunker import extract_tts_text_chunks, process_tts_chunk, clean_text_for_tts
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

        is_session_resume = prompt.startswith("[SESSION_RESUME")
        
        # Classify prompt before any guard checks
        is_system_event = prompt.startswith("[SYSTEM EVENT") or is_session_resume

        if is_session_resume:
            logger.info(f"[ClassroomAgentService] Intercepting session resume for {session_id}.")
            
            try:
                async with AsyncSessionLocal() as local_db:
                    from app.models.session import Session
                    from sqlalchemy.future import select
                    from datetime import datetime, timezone, timedelta
                    s_uuid = uuid.UUID(session_id)
                    res_sess = await local_db.execute(select(Session).filter(Session.id == s_uuid))
                    db_session = res_sess.scalars().first()
                    if db_session:
                        now = datetime.now(timezone.utc).replace(tzinfo=None)
                        if not db_session.last_resumed_at or (now - db_session.last_resumed_at) > timedelta(minutes=5):
                            logger.info(f"[ClassroomAgentService] Tracking resume time for {session_id}. No penalty applied.")
                            db_session.last_resumed_at = now  # type: ignore
                        else:
                            logger.info(f"[ClassroomAgentService] Rapid reconnection detected for {session_id}. Penalizing 15 seconds.")
                            db_session.time_consumed_minutes = float(db_session.time_consumed_minutes or 0.0) + 0.25  # type: ignore
                        await local_db.commit()
            except Exception as e:
                logger.error(f"[ClassroomAgentService] Failed to process session resume: {e}")

            text = "Welcome back! Let's pick up exactly where we left off."
            yield format_sse('agent_pipeline_log', step='pipeline_start', session_id=session_id, prompt=prompt)
            yield format_sse('transcript', sender='ai', text=text)
            
            try:
                async with AsyncSessionLocal() as local_db:
                    session_lang_code = await resolve_tts_language(local_db, session_id)
                cleaned_t = clean_text_for_tts(text)
                audio_content = await tts_service.synthesize(cleaned_t, session_lang_code, gender)
                if audio_content:
                    yield format_sse('audio', audioContent=audio_content)
            except Exception as e:
                logger.error(f"[ClassroomAgentService] Failed to synthesize intercept audio: {e}")
                
            yield format_sse('agent_pipeline_log', step='pipeline_end')
            yield format_sse('turn_complete')
            return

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

        # ---------------------------------------------------------
        # DIAGNOSTIC: Advanced Token Breakdown Logger
        # ---------------------------------------------------------
        try:
            tools_str = str([t.model_dump() for t in tools]) if tools else ""
            sys_ins_str = system_instruction if system_instruction else ""
            
            c_sys_task = client.aio.models.count_tokens(model=settings.GEMINI_MODEL, contents=sys_ins_str)
            c_hist_task = client.aio.models.count_tokens(model=settings.GEMINI_MODEL, contents=contents)  # type: ignore[arg-type]
            c_tools_task = client.aio.models.count_tokens(model=settings.GEMINI_MODEL, contents=tools_str) if tools_str else None
            
            tasks = [c_sys_task, c_hist_task]
            if c_tools_task:
                tasks.append(c_tools_task)
                
            results = await asyncio.gather(*tasks, return_exceptions=True)
            
            def _get_toks(res, default):
                if isinstance(res, BaseException):
                    return default
                val = getattr(res, "total_tokens", None)
                return int(val) if val is not None else default

            sys_toks = _get_toks(results[0], -1)
            hist_toks = _get_toks(results[1], -1)
            tool_toks = _get_toks(results[2], 0) if len(results) > 2 else 0
            
            logger.info(f"[Agent Pipeline] [TOKEN BREAKDOWN] System Prompt: {sys_toks} | History/Context: {hist_toks} | Tools: {tool_toks} | Estimated Total: {sys_toks + hist_toks + tool_toks}")
        except Exception as e:
            logger.warning(f"[Agent Pipeline] [TOKEN BREAKDOWN] Failed to count tokens: {e}")
        # ---------------------------------------------------------

        yield format_sse('agent_pipeline_log', step='pipeline_start', session_id=session_id, prompt=prompt)

        MAX_TOOL_CALLS_PER_TURN = 5
        tool_iterations = 0

        total_input_tokens = 0
        total_output_tokens = 0
        tools_called_this_turn = []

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

            intent_extracted = False
            stream_text_buffer = ""

            try:
                from app.services.agent.llm_resilience_service import llm_resilience_service
                
                stream = await llm_resilience_service.generate_content_stream_safe(
                    client=client,
                    model=settings.GEMINI_MODEL,
                    contents=contents,
                    config=config
                )

                STREAM_CHUNK_TIMEOUT_SECONDS = 45
                stream_iter = stream.__aiter__()
                stream_input_tokens = 0
                stream_output_tokens = 0
                while True:
                    try:
                        response = await asyncio.wait_for(
                            stream_iter.__anext__(),
                            timeout=STREAM_CHUNK_TIMEOUT_SECONDS
                        )
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        logger.error(f"[ClassroomAgentService] Gemini stream chunk timed out after {STREAM_CHUNK_TIMEOUT_SECONDS}s for session {session_id}")
                        yield format_sse('error', message="The AI took too long to respond. Please try again.")
                        has_tool_calls = False
                        break

                    if getattr(response, "usage_metadata", None):
                        md = response.usage_metadata
                        if getattr(md, "prompt_token_count", None):
                            stream_input_tokens = max(stream_input_tokens, md.prompt_token_count)
                        if getattr(md, "candidates_token_count", None):
                            stream_output_tokens = max(stream_output_tokens, md.candidates_token_count)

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
                        stream_text_buffer += chunk_text

                        # Extract inline <intent>...</intent> JSON block whenever it appears
                        if "<intent" in stream_text_buffer.lower():
                            if "</intent>" in stream_text_buffer.lower():
                                match = re.search(r'<intent\b[^>]*>(.*?)</intent>', stream_text_buffer, re.DOTALL | re.IGNORECASE)
                                if match:
                                    intent_str = match.group(1).strip()
                                    try:
                                        import json
                                        intent_data = json.loads(intent_str)
                                        from app.services.agent.tools.intent_tool import handle_intent_json
                                        async with AsyncSessionLocal() as local_db:
                                            intent_sse = await handle_intent_json(intent_data, local_db, session_id)
                                        for ic in intent_sse:
                                            yield ic
                                    except Exception as e:
                                        logger.warning(f"[ClassroomAgentService] Failed to parse inline intent JSON: {e}")
                                    stream_text_buffer = stream_text_buffer[:match.start()] + stream_text_buffer[match.end():]
                            else:
                                # Still accumulating <intent ...> tag, wait for closing tag before emitting text
                                continue

                        if stream_text_buffer:
                            to_emit = stream_text_buffer
                            stream_text_buffer = ""
                            ai_accumulated_text.append(to_emit)
                            turn_text_chunks.append(to_emit)
                            yield format_sse('transcript', sender='ai', text=to_emit)
                            
                            # Non-blocking streaming TTS chunking (sequential per user to avoid spamming the global queue)
                            tts_buffer += to_emit
                            tts_buffer, ready_texts = extract_tts_text_chunks(tts_buffer)
                            for ready_text in ready_texts:
                                prev_task = tts_tasks[-1] if tts_tasks else None
                                
                                async def wrap_tts(t=ready_text, p_task=prev_task):
                                    if p_task:
                                        try:
                                            await p_task
                                        except Exception:
                                            pass
                                    cleaned_t = clean_text_for_tts(t)
                                    return t, await tts_service.synthesize(cleaned_t, session_lang_code, gender)
                                    
                                task = asyncio.create_task(wrap_tts())
                                tts_tasks.append(task)
                            
                            # Yield completed audio tasks from the front of the queue without blocking Gemini text stream
                            while tts_tasks and tts_tasks[0].done():
                                original_text, audio_content = await tts_tasks.pop(0)
                                if audio_content == "FALLBACK_TO_WEB_TTS":
                                    yield format_sse('audio_fallback', text=original_text)
                                elif audio_content:
                                    yield format_sse('audio', audioContent=audio_content)

                    # Collect function calls from response chunk safely without duplicates
                    if response.function_calls:
                        has_tool_calls = True
                        for call in response.function_calls:
                            call_key = call.id or (call.name, str(call.args))
                            if call_key not in seen_call_ids:
                                seen_call_ids.add(call_key)
                                function_calls_to_run.append(call)

                if stream_text_buffer:
                    clean_rem = re.sub(r'<intent\b[^>]*>.*?(</intent>|$)', '', stream_text_buffer, flags=re.DOTALL | re.IGNORECASE).strip()
                    if clean_rem:
                        ai_accumulated_text.append(clean_rem)
                        turn_text_chunks.append(clean_rem)
                        yield format_sse('transcript', sender='ai', text=clean_rem)
                        tts_buffer += clean_rem
                    stream_text_buffer = ""
                
                total_input_tokens += stream_input_tokens
                total_output_tokens += stream_output_tokens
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
                tools_called_this_turn.append(fn_name)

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
            async def wrap_tts_final(t=final_text):
                return t, await tts_service.synthesize(t, session_lang_code, gender)
            task = asyncio.create_task(wrap_tts_final())
            tts_tasks.append(task)

        # Await and yield all remaining pending audio tasks in exact sequential order
        for task in tts_tasks:
            original_text, audio_content = await task
            if audio_content == "FALLBACK_TO_WEB_TTS":
                yield format_sse('audio_fallback', text=original_text)
            elif audio_content:
                yield format_sse('audio', audioContent=audio_content)
        tts_tasks.clear()

        # 3. Save full AI transcript to DB and trigger summarizer
        async with AsyncSessionLocal() as local_db:
            await finalize_turn(
                local_db, 
                session_id, 
                ai_accumulated_text, 
                input_tokens=total_input_tokens, 
                output_tokens=total_output_tokens
            )

        try:
            from app.services.agent.agent_observability import trace_turn
            trace_turn(
                session_id=session_id,
                prompt=prompt,
                ai_response="".join(ai_accumulated_text).strip(),
                input_tokens=total_input_tokens,
                output_tokens=total_output_tokens,
                tools_called=tools_called_this_turn
            )
        except Exception as e:
            logger.error(f"[Agent Pipeline] Observability error: {e}")

        # Signal turn complete
        yield format_sse('turn_complete')

classroom_agent_service = ClassroomAgentService()
