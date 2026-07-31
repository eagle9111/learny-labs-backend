import logging
import asyncio
from typing import AsyncGenerator
from google.genai import types
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.core.llm_client import get_llm_client
from app.services.agent.session_archive_service import session_archive_service

# Import our new sliced modules
from app.services.agent.hydration.history_builder import build_history_contents
from app.services.agent.hydration.config_resolver import resolve_tts_language
from app.services.agent.pre_processing.user_input_study import generate_user_input_study_instruction
from app.services.agent.streaming.sse_formatter import format_sse
from app.services.agent.streaming.tts_chunker import process_tts_chunk
from app.services.agent.tools.tool_registry import route_tool_call
from app.services.agent.post_processing.turn_finalizer import finalize_turn
from app.db.connection import SessionLocal as AsyncSessionLocal

logger = logging.getLogger(__name__)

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

        import re
        # Basic PII Scrubbing (SSN, Credit Cards)
        prompt = re.sub(r'\b(?:\d[ -]*?){13,16}\b|\b\d{3}[- ]?\d{2}[- ]?\d{4}\b', '[REDACTED PII]', prompt)

        # 1. Save user transcript
        if session_id:
            async with AsyncSessionLocal() as local_db:
                await session_archive_service.save_classroom_transcript(local_db, session_id, "user", prompt)

        # 2. Hydration: Build history and resolve configs concurrently
        async def _build_history():
            async with AsyncSessionLocal() as local_db:
                return await build_history_contents(local_db, session_id, prompt)
                
        async def _resolve_tts():
            async with AsyncSessionLocal() as local_db:
                return await resolve_tts_language(local_db, session_id)
                
        async def _generate_user_study():
            async with AsyncSessionLocal() as local_db:
                return await generate_user_input_study_instruction(local_db, session_id)

        contents, session_lang_code, study_instructions = await asyncio.gather(
            _build_history(),
            _resolve_tts(),
            _generate_user_study()
        )

        # 2.5 User Input Study / Metadata Extraction
        if study_instructions:
            system_instruction = f"{system_instruction}\n{study_instructions}"

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools,
            temperature=0.7,
        )

        ai_accumulated_text = []
        tts_buffer = ""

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
            model_parts = []

            try:
                from app.services.agent.llm_resilience_service import llm_resilience_service
                
                stream = await llm_resilience_service.generate_content_stream_safe(
                    client=client,
                    model=settings.GEMINI_MODEL,
                    contents=contents,
                    config=config
                )

                async for response in stream:
                    # Yield text response chunk
                    if response.text:
                        ai_accumulated_text.append(response.text)
                        yield format_sse('transcript', sender='ai', text=response.text)
                        
                        # Streaming TTS chunking
                        tts_buffer += response.text
                        tts_buffer, audio_chunks = await process_tts_chunk(tts_buffer, session_lang_code, gender)
                        for chunk in audio_chunks:
                            yield chunk

                    # Collect all parts returned in the candidates to preserve thoughts/signatures
                    if response.candidates and len(response.candidates) > 0:
                        candidate = response.candidates[0]
                        if candidate.content and candidate.content.parts:
                            model_parts.extend(candidate.content.parts)

                    # Collect function calls from response chunk
                    if response.function_calls:
                        has_tool_calls = True
                        for call in response.function_calls:
                            function_calls_to_run.append(call)
            except Exception as stream_err:
                logger.error(f"[ClassroomAgentService] Error streaming from Gemini: {stream_err}", exc_info=True)
                yield format_sse('error', message="The AI service encountered a temporary error.")
                break

            if not has_tool_calls:
                break

            # Append the assistant's turn containing all parts (including thoughts and signatures) to the conversation history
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

        # Catch any remaining text in the TTS buffer
        _, audio_chunks = await process_tts_chunk(tts_buffer, session_lang_code, gender, is_final=True)
        for chunk in audio_chunks:
            yield chunk

        # 3. Save full AI transcript to DB and trigger summarizer
        async with AsyncSessionLocal() as local_db:
            await finalize_turn(local_db, session_id, ai_accumulated_text)

        # Signal turn complete
        yield format_sse('turn_complete')

classroom_agent_service = ClassroomAgentService()
