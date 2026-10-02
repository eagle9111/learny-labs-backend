import logging
import asyncio
import re
import uuid
import time
from typing import AsyncGenerator, Any, cast
from google.genai import types
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import get_settings
from app.agents.classroom_agent.services.session_archive_service import session_archive_service

# Import our new sliced modules
from app.agents.classroom_agent.services.hydration.history_builder import build_history_contents
from app.agents.classroom_agent.services.hydration.config_resolver import resolve_tts_language, resolve_max_output_tokens
from app.agents.classroom_agent.services.pre_processing.user_input_study import generate_user_input_study_instruction
from app.agents.classroom_agent.services.streaming.tts_chunker import extract_tts_text_chunks, process_tts_chunk, clean_text_for_tts
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.shared.services.tts_service import tts_service
from app.shared.services.cache_service import cache_service
from app.agents.classroom_agent.tools.tool_registry import route_tool_call
from app.agents.classroom_agent.services.post_processing.turn_finalizer import finalize_turn
from app.db.connection import SessionLocal as AsyncSessionLocal
from app.agents.classroom_agent.services.classroom_dialogue_service import classroom_dialogue_service

from app.core.llm import (
    llm_service,
    ChatMessage,
    ToolDefinition,
    ToolFunction,
    ToolCall,
    ToolCallFunction,
    LLMRole,
)
import json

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

from app.common.text_sanitizer import (
    sanitize_ai_text as _sanitize_ai_text,
    has_unclosed_thinking_tag,
    deduplicate_consecutive_sentences,
    strip_duplicate_turn_greetings,
    extract_tagged_question,
)


def _extract_system_instruction_text(system_instruction: types.ContentUnion | None) -> str:
    if not system_instruction:
        return ""
    if isinstance(system_instruction, str):
        return system_instruction
    if isinstance(system_instruction, types.Part):
        return getattr(system_instruction, "text", None) or ""
    if isinstance(system_instruction, types.Content):
        return "".join(getattr(p, "text", "") or "" for p in (system_instruction.parts or []))
    if isinstance(system_instruction, list):
        parts_text: list[str] = []
        for item in system_instruction:
            if isinstance(item, str):
                parts_text.append(item)
            elif isinstance(item, types.Part):
                parts_text.append(getattr(item, "text", "") or "")
        return "\n".join(parts_text)
    return str(system_instruction)

def _calculate_token_cost(
    provider: str,
    input_tokens: int,
    output_tokens: int,
    cache_hit_tokens: int = 0,
    cache_miss_tokens: int = 0,
    model: str = ""
) -> float:
    from app.core.llm.pricing import calculate_llm_cost
    return calculate_llm_cost(
        provider=provider,
        model=model,
        prompt_tokens=input_tokens,
        completion_tokens=output_tokens,
        prompt_cache_hit_tokens=cache_hit_tokens,
        prompt_cache_miss_tokens=cache_miss_tokens
    ).cost_usd

def _contents_to_chat_messages(
    system_instruction: types.ContentUnion | None,
    contents: list[types.Content]
) -> list[ChatMessage]:
    messages: list[ChatMessage] = []
    sys_text = _extract_system_instruction_text(system_instruction)
    if sys_text:
        messages.append(ChatMessage(role=LLMRole.SYSTEM, content=sys_text))

    for c in contents:
        role = LLMRole.USER if c.role == "user" else LLMRole.ASSISTANT
        text_parts: list[str] = []
        tool_calls: list[ToolCall] = []
        tool_responses: list[ChatMessage] = []

        for p in (c.parts or []):
            if p.text:
                text_parts.append(p.text)
            if p.function_call is not None:
                fc = p.function_call
                args_str = json.dumps(fc.args or {}) if isinstance(fc.args, dict) else str(fc.args or "{}")
                call_id = fc.id or fc.name or ""
                func_name = fc.name or ""
                ts = getattr(p, "thought_signature", None)
                ts_str = ts.decode('utf-8', errors='replace') if isinstance(ts, (bytes, bytearray)) else (str(ts) if ts else None)
                tool_calls.append(
                    ToolCall(
                        id=call_id,
                        function=ToolCallFunction(name=func_name, arguments=args_str),
                        thought_signature=ts_str,
                    )
                )
            if p.function_response is not None:
                fr = p.function_response
                resp_str = json.dumps(fr.response or {}) if isinstance(fr.response, dict) else str(fr.response or "")
                fr_id = getattr(fr, "id", None) or getattr(fr, "name", None) or ""
                tool_responses.append(ChatMessage(role=LLMRole.TOOL, name=fr.name, tool_call_id=fr_id, content=resp_str))

        # If this content has tool_calls, emit assistant message first, then all tool responses
        if tool_calls:
            msg = ChatMessage(
                role=LLMRole.ASSISTANT,
                content="".join(text_parts) if text_parts else None,
                tool_calls=tool_calls,
            )
            messages.append(msg)
            # Pair tool responses with their call IDs
            for idx, tr in enumerate(tool_responses):
                if not tr.tool_call_id and idx < len(tool_calls):
                    tr.tool_call_id = tool_calls[idx].id
                messages.append(tr)
        elif tool_responses:
            for tr in tool_responses:
                messages.append(tr)
            if text_parts:
                messages.append(ChatMessage(role=LLMRole.USER, content="".join(text_parts)))
        elif text_parts:
            msg = ChatMessage(
                role=role,
                content="".join(text_parts),
            )
            messages.append(msg)

    return messages

def _tools_to_definitions(tools: list | None) -> list[ToolDefinition] | None:
    if not tools:
        return None
    defs: list[ToolDefinition] = []
    for t in tools:
        declarations = getattr(t, "function_declarations", None)
        if declarations:
            for decl in declarations:
                params = getattr(decl, "parameters", None)
                if params is not None:
                    if hasattr(params, "model_dump"):
                        params = params.model_dump(exclude_none=True)
                    elif hasattr(params, "to_dict"):
                        params = params.to_dict()
                    elif hasattr(params, "dict"):
                        params = params.dict()
                defs.append(
                    ToolDefinition(
                        type="function",
                        function=ToolFunction(
                            name=decl.name,
                            description=getattr(decl, "description", None),
                            parameters=params if isinstance(params, dict) else None,
                        ),
                    )
                )
    return defs if defs else None

class ClassroomAgentService:
    async def generate_classroom_stream_response(
        self,
        session_id: str,
        prompt: str,
        system_instruction: str,
        tools: list | None = None,
        db: AsyncSession | None = None,
        gender: str | None = None,
        user_id: str | None = None
    ) -> AsyncGenerator[str, None]:
        """
        Generates streaming Server-Sent Events (SSE) responses by feeding user input to Gemini
        and managing continuous function calling logic dynamically.
        """
        turn_id = str(uuid.uuid4())
        if user_id:
            await cache_service.set_active_turn(user_id, turn_id)

        last_supersede_check = time.monotonic()
        try:
            async for chunk in self._do_generate_stream(
                session_id=session_id,
                prompt=prompt,
                system_instruction=system_instruction,
                tools=tools,
                db=db,
                gender=gender,
                turn_id=turn_id
            ):
                if user_id:
                    now = time.monotonic()
                    # Check supersession every 500ms to avoid overwhelming Redis/memory while staying responsive
                    if now - last_supersede_check >= 0.5:
                        last_supersede_check = now
                        active_turn = await cache_service.get_active_turn(user_id)
                        if active_turn and active_turn != turn_id:
                            logger.info(f"[ClassroomAgentService] Turn {turn_id} for user {user_id} superseded by new request.")
                            break
                yield chunk
        except asyncio.CancelledError:
            logger.info(f"[ClassroomAgentService] Client disconnected for session {session_id[:8]}... Stream cancelled cleanly.")
        finally:
            if user_id:
                await cache_service.clear_active_turn(user_id, turn_id)

    async def _do_generate_stream(
        self,
        session_id: str,
        prompt: str,
        system_instruction: str,
        tools: list | None = None,
        db: AsyncSession | None = None,
        gender: str | None = None,
        turn_id: str | None = None
    ) -> AsyncGenerator[str, None]:
        settings = get_settings()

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
                    from datetime import datetime, timezone, timedelta
                    s_uuid = uuid.UUID(session_id)
                    res_sess = await local_db.execute(select(Session).filter(Session.id == s_uuid))
                    db_session = res_sess.scalars().first()
                    if db_session:
                        now = datetime.now(timezone.utc).replace(tzinfo=None)
                        if not db_session.last_resumed_at or (now - db_session.last_resumed_at) > timedelta(minutes=5):
                            logger.info(f"[ClassroomAgentService] Tracking resume time for {session_id}.")
                        db_session.last_resumed_at = now  # type: ignore
                        await local_db.commit()
            except Exception as e:
                logger.error(f"[ClassroomAgentService] Failed to process session resume: {e}")

            async with AsyncSessionLocal() as local_db:
                session_lang_code = await resolve_tts_language(local_db, session_id)

            text = classroom_dialogue_service.get_session_resume_greeting(session_lang_code)
            yield format_sse('agent_pipeline_log', step='pipeline_start', session_id=session_id, prompt=prompt)
            yield format_sse('transcript', sender='ai', text=text, turn_id=turn_id)
            
            try:
                cleaned_t = clean_text_for_tts(text)
                audio_content = await tts_service.synthesize(cleaned_t, session_lang_code, gender)
                if audio_content == "FALLBACK_TO_WEB_TTS":
                    yield format_sse('audio_fallback', text=cleaned_t)
                elif audio_content:
                    yield format_sse('audio', audioContent=audio_content)
            except Exception as e:
                logger.error(f"[ClassroomAgentService] Failed to synthesize intercept audio: {e}")
                yield format_sse('audio_fallback', text=text)
                
            yield format_sse('agent_pipeline_log', step='pipeline_end')
            yield format_sse('turn_complete')
            return

        # Prompt Injection Guard — catch clear adversarial jailbreak attempts before hitting Gemini
        if not is_system_event and _INJECTION_PATTERNS.search(prompt):
            logger.warning(f"[ClassroomAgentService] Prompt injection attempt blocked for session: {session_id}")
            async with AsyncSessionLocal() as local_db:
                guard_lang_code = await resolve_tts_language(local_db, session_id)
            deflection = classroom_dialogue_service.get_injection_deflection(guard_lang_code)
            yield format_sse('transcript', sender='ai', text=deflection, turn_id=turn_id)
            yield format_sse('turn_complete')
            return


        # Quiz Performance Metric Tracker
        if prompt.startswith("[QUIZ RESPONSE:") and session_id:
            try:
                is_right = "RIGHT!" in prompt
                async with AsyncSessionLocal() as local_db:
                    from app.models.session_memory import SessionMemory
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

        is_synthetic_prompt = (
            prompt.startswith("[SESSION_START:")
            or prompt.startswith("[SESSION_RESUME:")
            or prompt.startswith("[SYSTEM_")
            or prompt.startswith("[SYSTEM:")
            or prompt.startswith("[System:")
            or prompt.startswith("*[System:")
            or prompt.startswith("[IDLE_PING")
            or (prompt.startswith("[") and prompt.endswith("]"))
        )

        if session_id and not is_system_event and not is_synthetic_prompt:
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
            if lang_str.lower() == "arabic":
                reminder = "\n\n[SYSTEM OVERRIDE REMINDER: You MUST answer exclusively in Arabic using Arabic letters and script (حروف عربية). Even if the student speaks in English or prior transcript is in English, output your dialogue in Arabic. Do not use English or Latin letters.]"
            else:
                reminder = f"\n\n[SYSTEM OVERRIDE REMINDER: You MUST answer exclusively in {lang_str}. Do not use any other language.]"
            if not contents[-1].parts:
                contents[-1].parts = [types.Part.from_text(text=reminder)]
            else:
                contents[-1].parts[-1].text = (contents[-1].parts[-1].text or "") + reminder

        # When tools are enabled or when using a reasoning provider like Qwen or DeepSeek, ensure token budget allows complete payloads.
        primary_lower = (settings.PRIMARY_LLM_PROVIDER or "").lower()
        is_reasoning_provider = primary_lower.startswith("qwen") or primary_lower.startswith("deepseek")
        if is_reasoning_provider:
            effective_max_tokens = 8192 if tools else max(max_output_tokens, 4096)
        else:
            effective_max_tokens = max(max_output_tokens, 2048) if tools else max_output_tokens

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools,
            temperature=0.7,
            max_output_tokens=effective_max_tokens,
            thinking_config=types.ThinkingConfig(
                thinking_level=cast(Any, "MINIMAL")
            ),
        )

        ai_accumulated_text = []
        active_question_emitted = False
        tts_buffer = ""
        tts_tasks: list[asyncio.Task] = []
        turn_start_time = asyncio.get_event_loop().time()
        first_token_time = None

        short_prompt = prompt[:70] + "..." if len(prompt) > 70 else prompt
        short_sess = session_id[:8] if session_id else "unknown"
        tool_count = sum(len(t.function_declarations or []) for t in (tools or [])) if tools else 0
        prompt_type = "SESSION_START" if prompt.startswith("[SESSION_START") else "IDLE_PING" if prompt.startswith("[IDLE_PING") else "QUIZ" if prompt.startswith("[QUIZ") else "USER_CHAT"
        logger.info(f"▶ [AI 🧠 Turn Start] session={short_sess} | type={prompt_type} | prompt=\"{short_prompt}\" | provider={settings.PRIMARY_LLM_PROVIDER} | max_tokens={max_output_tokens} | tools={tool_count}")

        yield format_sse('agent_pipeline_log', step='pipeline_start', session_id=session_id, prompt=prompt)

        MAX_TOOL_CALLS_PER_TURN = 5
        tool_iterations = 0

        total_input_tokens = 0
        total_output_tokens = 0
        total_cache_hit_tokens = 0
        total_cache_miss_tokens = 0
        tools_called_this_turn = []
        encountered_stream_error = False

        # Tool loop: continuous execution until model decides to stop calling tools
        while True:
            tool_iterations += 1
            if tool_iterations > MAX_TOOL_CALLS_PER_TURN:
                logger.warning(f"[ClassroomAgentService] Hit MAX_TOOL_CALLS_PER_TURN ({MAX_TOOL_CALLS_PER_TURN}). Aborting loop to prevent hallucination drain.")
                fallback_msg = classroom_dialogue_service.get_tool_loop_fallback(session_lang_code)
                ai_accumulated_text.append(fallback_msg)
                yield format_sse('transcript', sender='ai', text=fallback_msg, turn_id=turn_id)
                break

            has_tool_calls = False
            function_calls_to_run = []
            seen_call_ids = set()
            turn_text_chunks = []
            stream_finish_reason = None

            intent_extracted = False
            stream_text_buffer = ""

            try:
                chat_messages = _contents_to_chat_messages(config.system_instruction, contents)
                tool_defs = _tools_to_definitions(config.tools)

                logger.info(f"🚀 [AI ⚡ LLM Invoked] iteration={tool_iterations} | messages_count={len(chat_messages)} | tools={len(tool_defs or [])} | provider={settings.PRIMARY_LLM_PROVIDER}")

                stream = llm_service.stream_chat(
                    messages=chat_messages,
                    tools=tool_defs,
                    temperature=config.temperature or 0.7,
                    max_tokens=config.max_output_tokens,
                )

                yield format_sse('agent_pipeline_log', step='thinking')

                TOTAL_STREAM_TIMEOUT_SECONDS = 90
                HEARTBEAT_INTERVAL_SECONDS = 2.5
                stream_iter = stream.__aiter__()
                stream_input_tokens = 0
                stream_output_tokens = 0
                stream_cache_hit_tokens = 0
                stream_cache_miss_tokens = 0
                last_chunk_time = asyncio.get_event_loop().time()
                async def _get_next_chunk() -> Any:
                    return await anext(stream_iter)


                next_chunk_task: asyncio.Task | None = None

                while True:
                    if next_chunk_task is None:
                        next_chunk_task = asyncio.create_task(_get_next_chunk())
                    try:
                        chunk = await asyncio.wait_for(
                            asyncio.shield(next_chunk_task),
                            timeout=HEARTBEAT_INTERVAL_SECONDS
                        )
                        next_chunk_task = None
                        last_chunk_time = asyncio.get_event_loop().time()
                    except StopAsyncIteration:
                        next_chunk_task = None
                        break
                    except asyncio.TimeoutError:
                        now_time = asyncio.get_event_loop().time()
                        if now_time - last_chunk_time >= TOTAL_STREAM_TIMEOUT_SECONDS:
                            logger.error(f"[ClassroomAgentService] ❌ LLM stream chunk timed out after {TOTAL_STREAM_TIMEOUT_SECONDS}s for session {session_id}")
                            if next_chunk_task and not next_chunk_task.done():
                                next_chunk_task.cancel()
                            yield format_sse('error', message="The AI took too long to respond. Please try again.")
                            has_tool_calls = False
                            break
                        # Send periodic thinking heartbeat to keep SSE connection alive and reset client watchdog
                        yield format_sse('agent_pipeline_log', step='thinking')
                        continue
                    except Exception as chunk_err:
                        next_chunk_task = None
                        raise chunk_err

                    if first_token_time is None and (chunk.text or chunk.tool_calls):
                        first_token_time = asyncio.get_event_loop().time()
                        ttft_ms = int((first_token_time - turn_start_time) * 1000)
                        logger.info(f"⚡ [AI 💬 TTFT] session={short_sess} | Time to first token: {ttft_ms}ms")

                    if chunk.usage:
                        if chunk.usage.prompt_tokens:
                            stream_input_tokens = max(stream_input_tokens, chunk.usage.prompt_tokens)
                        if chunk.usage.completion_tokens:
                            stream_output_tokens = max(stream_output_tokens, chunk.usage.completion_tokens)
                        if chunk.usage.prompt_cache_hit_tokens:
                            stream_cache_hit_tokens = max(stream_cache_hit_tokens, chunk.usage.prompt_cache_hit_tokens)
                        if chunk.usage.prompt_cache_miss_tokens:
                            stream_cache_miss_tokens = max(stream_cache_miss_tokens, chunk.usage.prompt_cache_miss_tokens)

                    if chunk.finish_reason is not None:
                        stream_finish_reason = chunk.finish_reason

                    chunk_text = chunk.text
                    if chunk_text:
                        stream_text_buffer += chunk_text

                        # Extract inline <intent>...</intent> JSON block whenever it appears
                        if not intent_extracted:
                            match = re.search(r'<\s*intent\b[^>]*>(.*?)</\s*intent\s*>', stream_text_buffer, re.DOTALL | re.IGNORECASE)
                            if match:
                                intent_str = match.group(1).strip()
                                try:
                                    intent_data = json.loads(intent_str)
                                    logger.info(f"💭 [AI 💡 Intent] session={short_sess} | action={intent_data.get('action', 'none')} | reason='{intent_data.get('reason', '')}'")
                                    yield format_sse('agent_pipeline_log', step='analyzing_intent', intent=intent_data)
                                    from app.agents.classroom_agent.tools.intent_tool import handle_intent_json

                                    async with AsyncSessionLocal() as local_db:
                                        intent_sse = await handle_intent_json(intent_data, local_db, session_id)
                                    for ic in intent_sse:
                                        yield ic
                                except Exception as e:
                                    logger.warning(f"[ClassroomAgentService] Failed to parse inline intent JSON: {e}")
                                before = stream_text_buffer[:match.start()]
                                after = stream_text_buffer[match.end():]
                                if before and after and not before.endswith((' ', '\n')) and not after.startswith((' ', '\n')):
                                    stream_text_buffer = before + " " + after
                                else:
                                    stream_text_buffer = before + after
                                intent_extracted = True
                            else:
                                # Lookahead check: buffer only if an <intent block is actively forming
                                if "<intent" in stream_text_buffer.lower() and len(stream_text_buffer) < 300:
                                    continue
                                
                                # If buffer gets large without a match, assume no intent exists.
                                if len(stream_text_buffer) >= 300 or "<intent" not in stream_text_buffer.lower():
                                    intent_extracted = True

                        # Tag lookahead: if an open tag (<think, <thought, <section, <question, <topic, <call) is forming, buffer until closed
                        if (has_unclosed_thinking_tag(stream_text_buffer) or re.search(r'<[\s\u061b;،,.\-_/]*\/?[\s\u061b;،,.\-_]*(?:section|question|topic|intent|call|think|thought)[^>]*$', stream_text_buffer, re.IGNORECASE)) and len(stream_text_buffer) < 4000:
                            continue

                        if stream_text_buffer:
                            to_emit = _sanitize_ai_text(stream_text_buffer, strip=False)
                            stream_text_buffer = ""
                            if to_emit:
                                ai_accumulated_text.append(to_emit)
                                turn_text_chunks.append(to_emit)
                                yield format_sse('transcript', sender='ai', text=to_emit, turn_id=turn_id)
                                
                                if not active_question_emitted:
                                    tagged_q = extract_tagged_question("".join(ai_accumulated_text), allow_unclosed=False)
                                    if tagged_q:
                                        active_question_emitted = True
                                        yield format_sse('active_question', question=tagged_q, turn_id=turn_id)

                                # Non-blocking streaming TTS chunking with parallel synthesis
                                tts_buffer += to_emit
                                tts_buffer, ready_texts = extract_tts_text_chunks(tts_buffer)
                                for ready_text in ready_texts:
                                    cleaned_t = clean_text_for_tts(ready_text)
                                    async def wrap_tts(t=ready_text, c_t=cleaned_t):
                                        return c_t, await tts_service.synthesize(c_t, session_lang_code, gender)
                                            
                                    task = asyncio.create_task(wrap_tts())
                                    tts_tasks.append(task)
                            
                            # Yield completed audio tasks from the front of the queue in FIFO order
                            while tts_tasks and tts_tasks[0].done():
                                original_text, audio_content = await tts_tasks.pop(0)
                                if audio_content == "FALLBACK_TO_WEB_TTS":
                                    yield format_sse('audio_fallback', text=original_text)
                                elif audio_content:
                                    yield format_sse('audio', audioContent=audio_content)

                    # Collect function calls from response chunk safely without duplicates
                    if chunk.tool_calls:
                        has_tool_calls = True
                        for call in chunk.tool_calls:
                            fn_name = (
                                getattr(call, "name", None)
                                or (call.function.name if getattr(call, "function", None) else None)
                                or ""
                            )
                            call_id = (
                                getattr(call, "id", None)
                                or fn_name
                                or f"call_{len(function_calls_to_run)}"
                            )
                            raw_args = (
                                getattr(call, "args", None)
                                or (call.function.arguments if getattr(call, "function", None) else {})
                            )
                            call_key = f"{call_id}_{fn_name}_{str(raw_args)}"
                            if call_key not in seen_call_ids:
                                seen_call_ids.add(call_key)
                                if isinstance(raw_args, str):
                                    try:
                                        args_dict = json.loads(raw_args)
                                    except Exception as parse_err:
                                        logger.warning(f"[ClassroomAgentService] Tool args JSON parse error ({parse_err}). Length={len(raw_args)}: {raw_args[:200]}")
                                        args_dict = None
                                elif isinstance(raw_args, dict):
                                    args_dict = raw_args
                                else:
                                    args_dict = None
                                
                                if args_dict is not None:
                                    class _FC:
                                        def __init__(self, name, args, cid, thought_sig=None):
                                            self.name = name
                                            self.args = args
                                            self.id = cid
                                            self.thought_signature = thought_sig
                                    function_calls_to_run.append(_FC(fn_name, args_dict, call_id, getattr(call, "thought_signature", None)))

                if stream_text_buffer:
                    clean_rem = re.sub(r'<\s*intent\b[^>]*>.*?(</intent>|$)', ' ', stream_text_buffer, flags=re.DOTALL | re.IGNORECASE)
                    clean_rem = _sanitize_ai_text(clean_rem, strip=False)
                    if clean_rem:
                        ai_accumulated_text.append(clean_rem)
                        turn_text_chunks.append(clean_rem)
                        yield format_sse('transcript', sender='ai', text=clean_rem, turn_id=turn_id)
                        tts_buffer += clean_rem
                        if not active_question_emitted:
                            tagged_q = extract_tagged_question("".join(ai_accumulated_text), allow_unclosed=False)
                            if tagged_q:
                                active_question_emitted = True
                                yield format_sse('active_question', question=tagged_q, turn_id=turn_id)
                    stream_text_buffer = ""
                
                total_input_tokens += stream_input_tokens
                total_output_tokens += stream_output_tokens
                total_cache_hit_tokens += stream_cache_hit_tokens
                total_cache_miss_tokens += stream_cache_miss_tokens
            except Exception as stream_err:
                logger.error(f"❌ [AI Stream Error] session={short_sess}... - {stream_err}")
                yield format_sse('error', message="The AI service encountered a temporary error.")
                encountered_stream_error = True
                break

            if encountered_stream_error:
                break

            # Handle broken model responses: MALFORMED_FUNCTION_CALL, MAX_TOKENS, or length with 0 usable output.
            # Step 1: Boost max_output_tokens (8192 for DeepSeek, 2048 for others) to allow complex tool calls / reasoning to complete.
            # Step 2: If still failing at max tokens, retry WITHOUT tools as final text fallback.
            _fr_str = str(stream_finish_reason) if stream_finish_reason else ''
            _is_broken = (
                _fr_str in ('FinishReason.MALFORMED_FUNCTION_CALL', 'FinishReason.MAX_TOKENS', 'FinishReason.LENGTH', 'length')
                and not turn_text_chunks
                and not function_calls_to_run
            )
            if _is_broken:
                primary_prov = (settings.PRIMARY_LLM_PROVIDER or "").lower()
                is_high_capacity = primary_prov.startswith("qwen") or primary_prov.startswith("deepseek")
                target_boost = 8192 if is_high_capacity else 2048
                if (config.max_output_tokens or 0) < target_boost and config.tools is not None:
                    logger.warning(f"[ClassroomAgentService] {_fr_str} with 0 text/tools (tokens={config.max_output_tokens}) — boosting max_output_tokens to {target_boost} (iteration {tool_iterations})")
                    config = types.GenerateContentConfig(
                        system_instruction=config.system_instruction,
                        tools=config.tools,
                        temperature=config.temperature,
                        max_output_tokens=target_boost,
                        thinking_config=config.thinking_config,
                    )
                    continue  # Retry with boosted token limit
                elif config.tools is not None:
                    logger.warning(f"[ClassroomAgentService] {_fr_str} with 0 text/tools at max tokens — retrying without tools (iteration {tool_iterations})")
                    config = types.GenerateContentConfig(
                        system_instruction=config.system_instruction,
                        tools=None,
                        temperature=config.temperature,
                        max_output_tokens=target_boost,
                        thinking_config=config.thinking_config,
                    )
                    continue  # Retry without tools as fallback

            if not has_tool_calls:
                break

            # Construct clean model parts for conversation history (retaining thought_signature on function_call parts)
            model_parts = []
            turn_text = "".join(turn_text_chunks).strip()
            if turn_text:
                model_parts.append(types.Part.from_text(text=turn_text))
            
            for call in function_calls_to_run:
                fc_part = types.Part(
                    function_call=types.FunctionCall(
                        name=call.name,
                        args=call.args or {},
                        id=call.id
                    )
                )
                ts = getattr(call, "thought_signature", None)
                if ts:
                    fc_part.thought_signature = ts.encode('utf-8') if isinstance(ts, str) else ts
                model_parts.append(fc_part)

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

                tool_labels = {
                    'read_project_document': 'Reading study document...',
                    'manage_board_grid': 'Updating blackboard...',
                    'search_image': 'Searching visual reference...',
                    'search_web': 'Searching educational facts...',
                    'read_board_item': 'Reviewing board content...',
                    'render_simulation': 'Building interactive simulation...',
                    'render_code_node': 'Preparing code editor...'
                }
                tool_label = tool_labels.get(fn_name, f'Working on {fn_name}...')

                yield format_sse('agent_pipeline_log', step='tool_exec', tool_name=fn_name, args=fn_args, label=tool_label)

                logger.info(f"🛠️ [AI 🔧 Tool #{tool_iterations}] session={short_sess} | invoking tool='{fn_name}' | args={json.dumps(fn_args)[:150]}")
                tool_t0 = asyncio.get_event_loop().time()

                # Route tool execution
                async with AsyncSessionLocal() as local_db:
                    result_payload, sse_chunks = await route_tool_call(fn_name, fn_args, local_db, session_id)

                tool_dur_ms = int((asyncio.get_event_loop().time() - tool_t0) * 1000)
                logger.info(f"✅ [AI 🔧 Tool Completed] tool='{fn_name}' | duration={tool_dur_ms}ms")

                for chunk in sse_chunks:
                    yield chunk

                tool_responses.append(
                    types.Part(
                        function_response=types.FunctionResponse(
                            name=fn_name,
                            response=result_payload,
                            id=fn_id
                        )
                    )
                )

            # Guarantee that Gemini continues speaking to the student after tool calls
            # If the tutor already spoke substantial text/question before calling the tool,
            # instruct the model NOT to repeat its greeting, intro, or check question!
            turn_text_so_far = "".join(turn_text_chunks).strip()
            has_spoken_already = bool(turn_text_so_far and len(turn_text_so_far) > 20)

            if has_spoken_already:
                tool_prompt = (
                    "[Tool execution complete. The blackboard/simulation has been updated and is visible to the student. "
                    "You ALREADY introduced the lesson and asked your check question in this turn. "
                    "Do NOT repeat your greeting or check question. Conclude this turn immediately without repeating yourself.]"
                )
            else:
                last_call = function_calls_to_run[-1] if function_calls_to_run else None
                last_action = last_call.args.get("action") if (last_call and last_call.name == "manage_board_grid") else None
                if last_action == "clear":
                    tool_prompt = (
                        "[Blackboard has been cleared. The blackboard is now EMPTY. "
                        "You MUST now immediately invoke manage_board_grid(action='add', content_type='text', content=...) to render the active problem/concept card on the board! "
                        "Do NOT speak or conclude until the problem card has been posted to the board.]"
                    )
                else:
                    tool_prompt = (
                        "[Tool execution complete. The content is now visible on the student's blackboard. "
                        "Speak directly to the student now with 1-2 concise conversational sentences. Do NOT recite raw formulas or equations aloud.]"
                    )

            tool_responses.append(
                types.Part.from_text(text=tool_prompt)
            )

            # Append the user's turn containing function responses to continue generation
            contents.append(
                types.Content(
                    role="user",
                    parts=tool_responses
                )
            )

        # Auto-Board Sync Failsafe:
        # If the LLM talked without invoking manage_board_grid, but either the student asked to advance/show a page,
        # or the AI verbally referenced advancing/turning to a page, automatically update the blackboard!
        if not tools_called_this_turn and not is_system_event and session_id:
            try:
                spoken_text = "".join(ai_accumulated_text).lower()
                user_prompt_lower = (prompt or "").lower()
                advance_signals = [
                    "next", "continue", "move on", "proceed", "what's next", "done",
                    "التالي", "استمر", "الصفحة التالية", "ابدأ", "اعرض", "show me",
                    "let's proceed", "let's move", "go to", "advance",
                    "completed", "finished", "you've completed", "we've finished", "you completed",
                    "انتهينا", "اكملنا", "لننتقل", "ننتقل"
                ]
                user_wants_advance = any(sig in user_prompt_lower for sig in advance_signals)
                ai_advances = any(sig in spoken_text for sig in [
                    "next page", "let's turn", "let's look at page", "let's examine page",
                    "moving to page", "advancing to page", "turning to page",
                    "الصفحة التالية", "لننتقل", "ننتقل إلى",
                    # Detect when AI says "you've completed the analysis" style phrases (triggers page flip)
                    "completed the analysis", "completed this section", "completed this page",
                    "finished this section", "finished this page", "done with this page",
                    "انتهينا من", "أكملنا", "أنهينا تحليل"
                ])
                page_match = re.search(r'(?:page|صفحة|p\.)\s*(\d+)', spoken_text)

                if user_wants_advance or ai_advances or page_match:
                    async with AsyncSessionLocal() as local_db:
                        from app.shared.services.document_progress_service import document_progress_service
                        active_doc, active_page = await document_progress_service.get_active_document_and_page(local_db, uuid.UUID(session_id))
                        if active_doc:
                            target_page = int(page_match.group(1)) if page_match else ((active_page or 1) + 1)
                            img_content = f"/api/v1/documents/{active_doc.id}/pages/{target_page}"
                            board_res, board_sse = await route_tool_call(
                                "manage_board_grid",
                                {"action": "add", "content_type": "image", "content": img_content},
                                local_db,
                                session_id
                            )
                            for chunk in board_sse:
                                yield chunk
                            logger.info(f"🔄 [Auto-Board Sync] Auto-advanced blackboard to Page {target_page} for doc '{active_doc.filename}'")
            except Exception as sync_err:
                logger.warning(f"[Auto-Board Sync] Failed: {sync_err}")

        # Failsafe: If AI generated 0 text (e.g. model stopped prematurely or after tool call), emit a friendly response

        # NOTE: Fallback text is NOT added to ai_accumulated_text to avoid poisoning the transcript DB history,
        # which would cause the model to mirror the fallback in future turns.
        # Failsafe: If AI generated 0 text (e.g. model stopped prematurely or after tool call), emit a friendly localized response
        full_ai_text = "".join(ai_accumulated_text).strip()
        if not full_ai_text and not encountered_stream_error:
            lang_code = (session_lang_code or "en").lower()
            if lang_code.startswith("ar"):
                fallback_text = "أنا جاهز ومستعد لمساعدتك! ما المفهوم أو المسألة التي تود أن نبدأ بها؟"
            elif lang_code.startswith("fr"):
                fallback_text = "Je suis prêt ! Quel sujet souhaitez-vous explorer aujourd'hui ?"
            elif lang_code.startswith("es"):
                fallback_text = "¡Estoy listo! ¿Qué concepto te gustaría explorar ahora?"
            elif lang_code.startswith("de"):
                fallback_text = "Ich bin bereit! Welches Thema möchtest du heute besprechen?"
            else:
                fallback_text = "I'm ready! What concept or problem would you like to explore next?"

            logger.warning(f"[ClassroomAgentService] AI generated 0 text for session {session_id[:8]}... — emitting localized fallback: '{fallback_text}'")
            yield format_sse('transcript', sender='ai', text=fallback_text, turn_id=turn_id)
            tts_buffer += fallback_text

        # Catch any remaining text in the TTS buffer and launch final synthesis task
        tts_buffer, final_texts = extract_tts_text_chunks(tts_buffer, is_final=True)
        for final_text in final_texts:
            cleaned_final = clean_text_for_tts(final_text)
            async def wrap_tts_final(t=final_text, c_t=cleaned_final):
                return c_t, await tts_service.synthesize(c_t, session_lang_code, gender)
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

        # 3. Clean full AI transcript, deduplicate any duplicate greeting blocks or sentences, and save to DB
        full_ai_text = "".join(ai_accumulated_text).strip()
        cleaned_ai_text = _sanitize_ai_text(strip_duplicate_turn_greetings(deduplicate_consecutive_sentences(full_ai_text)))

        budget_info = None
        is_session_flagged = False
        async with AsyncSessionLocal() as local_db:
            budget_res = await finalize_turn(
                local_db, 
                session_id, 
                [cleaned_ai_text] if cleaned_ai_text else ai_accumulated_text, 
                input_tokens=total_input_tokens, 
                output_tokens=total_output_tokens
            )
            if isinstance(budget_res, dict):
                budget_info = budget_res
            try:
                from app.models.session import Session as SessionModel
                s_res = await local_db.execute(select(SessionModel).filter(SessionModel.id == uuid.UUID(session_id)))
                s_obj = s_res.scalars().first()
                if s_obj and s_obj.is_flagged:
                    is_session_flagged = True
            except Exception as f_err:
                logger.debug(f"[Classroom Agent] Flag check error: {f_err}")

        try:
            from app.agents.classroom_agent.services.agent_observability import trace_turn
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

        turn_duration = asyncio.get_event_loop().time() - turn_start_time
        total_toks = total_input_tokens + total_output_tokens
        from app.core.llm.pricing import calculate_llm_cost
        primary_prov = (settings.PRIMARY_LLM_PROVIDER or "").lower()
        active_model = getattr(settings, "QWEN_MODEL", "") if primary_prov.startswith("qwen") else getattr(settings, "DEEPSEEK_MODEL", "")
        cost_breakdown = calculate_llm_cost(
            provider=settings.PRIMARY_LLM_PROVIDER,
            model=active_model,
            prompt_tokens=total_input_tokens,
            completion_tokens=total_output_tokens,
            prompt_cache_hit_tokens=total_cache_hit_tokens,
            prompt_cache_miss_tokens=total_cache_miss_tokens
        )
        cost_usd = cost_breakdown.cost_usd
        logger.info(
            f"📊 [AI 📈 Turn Complete] session={short_sess} | prompt_type={prompt_type} | "
            f"tier={cost_breakdown.tier} | peak={cost_breakdown.is_peak} | "
            f"input_tokens={total_input_tokens:,} (cache_hit={cost_breakdown.cache_hit_tokens:,}, cache_miss={cost_breakdown.cache_miss_tokens:,}, hit_ratio={cost_breakdown.cache_hit_ratio*100:.1f}%) | "
            f"output_tokens={total_output_tokens:,} | total_tokens={total_toks:,} | "
            f"est_cost=${cost_usd:.6f} | duration={turn_duration:.2f}s | tools_called={tools_called_this_turn}"
        )

        # Signal pipeline end and turn complete
        if not active_question_emitted:
            tagged_q = extract_tagged_question("".join(ai_accumulated_text), allow_unclosed=True)
            if tagged_q:
                active_question_emitted = True
                yield format_sse('active_question', question=tagged_q, turn_id=turn_id)

        yield format_sse('agent_pipeline_log', step='pipeline_end')
        if budget_info:
            yield format_sse('turn_complete', turn_id=turn_id, budget=budget_info)
        else:
            yield format_sse('turn_complete', turn_id=turn_id)

        if is_session_flagged:
            yield format_sse('error', message='Session limit reached ($0.50 of data used). Session paused for fair usage review.')

classroom_agent_service = ClassroomAgentService()
