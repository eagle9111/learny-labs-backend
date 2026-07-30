import json
import asyncio
import logging
import uuid
from typing import AsyncGenerator
from google.genai import types
from sqlalchemy.orm import Session
from app.core.config import get_settings
from app.core.llm_client import get_llm_client
from app.models.session_transcript import SessionTranscript
from app.services.agent.session_archive_service import session_archive_service
from app.services.agent.image_search_service import image_search_service
from app.agent.memory_summarizer import summarize_session_memory

logger = logging.getLogger(__name__)

class ClassroomAgentService:
    async def generate_classroom_stream_response(
        self,
        session_id: str,
        prompt: str,
        system_instruction: str,
        tools: list | None = None,
        db: Session | None = None
    ) -> AsyncGenerator[str, None]:
        """
        Generates streaming Server-Sent Events (SSE) responses by feeding user input to Gemini
        and managing continuous function calling logic dynamically.
        """
        settings = get_settings()
        client = get_llm_client()

        # 1. Save user transcript
        if db and session_id:
            session_archive_service.save_classroom_transcript(db, session_id, "user", prompt)

        # 2. Build history contents
        contents = []
        if db and session_id:
            try:
                s_uuid = uuid.UUID(session_id)
                transcripts = db.query(SessionTranscript).filter(
                    SessionTranscript.session_id == s_uuid
                ).order_by(SessionTranscript.created_at.asc()).all()

                # Build model chat format history
                for tx in transcripts:
                    role = "user" if tx.sender == "user" else "model"
                    contents.append(
                        types.Content(
                            role=role,
                            parts=[types.Part.from_text(text=str(tx.text))]
                        )
                    )
            except Exception as err:
                logger.error(f"[ClassroomAgentService] Failed to fetch transcripts history: {err}")

        # If no history or history fetch failed, start with the user prompt
        if not contents:
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=prompt)]
                )
            )

        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            tools=tools,
            temperature=0.7,
        )

        ai_accumulated_text = []

        logger.info(f"[Agent Pipeline] --- STARTING TURN --- Session: {session_id} | User Prompt: '{prompt}'")
        yield f"data: {json.dumps({'type': 'agent_pipeline_log', 'step': 'pipeline_start', 'session_id': session_id, 'prompt': prompt})}\n\n"

        # Tool loop: continuous execution until model decides to stop calling tools
        while True:
            has_tool_calls = False
            function_calls_to_run = []
            model_parts = []

            try:
                async for response in await client.aio.models.generate_content_stream(
                    model=settings.GEMINI_MODEL,
                    contents=contents,
                    config=config
                ):
                    # Yield text response chunk
                    if response.text:
                        ai_accumulated_text.append(response.text)
                        yield f"data: {json.dumps({'type': 'transcript', 'sender': 'ai', 'text': response.text})}\n\n"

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
                logger.error(f"[ClassroomAgentService] Error streaming from Gemini: {stream_err}")
                yield f"data: {json.dumps({'type': 'error', 'message': str(stream_err)})}\n\n"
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
                yield f"data: {json.dumps({'type': 'agent_pipeline_log', 'step': 'tool_exec', 'tool_name': fn_name, 'args': fn_args})}\n\n"

                result_payload = {"status": "success", "result": "action completed"}

                if fn_name == "write_to_board_grid":
                    content = fn_args.get("content", "")
                    content_type = fn_args.get("content_type", "text")
                    priority = fn_args.get("priority", "medium")
                    if content:
                        logger.info(f"[Agent Pipeline] [STEP 3 Board Updated] Content: '{content[:40]}...' | Type: {content_type}")
                        yield f"data: {json.dumps({'type': 'board_grid_update', 'content': content, 'content_type': content_type, 'priority': priority})}\n\n"
                        yield f"data: {json.dumps({'type': 'transcript', 'sender': 'ai', 'text': f'[BOARD] {content} [/BOARD]'})}\n\n"
                        if db and session_id:
                            session_archive_service.save_classroom_board_note(db, session_id, content)
                        result_payload = {"status": "success", "result": f"wrote to board: {content[:20]}..."}

                elif fn_name == "record_question_analysis":
                    result_payload = {"status": "success", "result": "no-op"}

                elif fn_name == "analyze_student_intent":
                    understanding = fn_args.get("student_understanding", "partial")
                    state = fn_args.get("perceived_state", "engaged")
                    insight = fn_args.get("insight", "")
                    logger.info(f"[Agent Pipeline] [STEP 1 Intent Analyzed] Understanding: '{understanding}' | State: '{state}' | Insight: '{insight}'")
                    yield f"data: {json.dumps({'type': 'student_intent_update', 'understanding': understanding, 'state': state, 'insight': insight})}\n\n"
                    result_payload = {"status": "success", "result": "student intent recorded"}

                elif fn_name == "search_image":
                    query = fn_args.get("query", "")
                    desc = fn_args.get("description", "")
                    priority = fn_args.get("priority", "high")
                    logger.info(f"[Agent Pipeline] [STEP 3 Image Searched] Query: '{query}'")
                    if query:
                        try:
                            # Resolve tutor language from the database session object
                            from app.models.session import Session as SessionModel
                            session_lang = "english"
                            if db and session_id:
                                try:
                                    s_uuid = uuid.UUID(session_id)
                                    session_obj = db.query(SessionModel).filter(SessionModel.id == s_uuid).first()
                                    if session_obj and session_obj.language:
                                        session_lang = session_obj.language.value if hasattr(session_obj.language, 'value') else str(session_obj.language)
                                except Exception as err:
                                    logger.warning(f"[ClassroomAgentService] Failed to resolve session language: {err}")

                            image_data = await image_search_service.search_image(query, language=session_lang)
                            img_url = image_data.get("image_url") or ""
                            title_val = image_data.get("title")
                            title = title_val if isinstance(title_val, str) else str(query)
                            board_content = f"{desc}\n![{title}]({img_url})" if desc else f"![{title}]({img_url})"

                            yield f"data: {json.dumps({'type': 'board_grid_update', 'content': img_url, 'content_type': 'image', 'priority': priority, 'title': title, 'description': desc})}\n\n"
                            yield f"data: {json.dumps({'type': 'transcript', 'sender': 'ai', 'text': f'[BOARD] {board_content} [/BOARD]'})}\n\n"
                            if db and session_id:
                                session_archive_service.save_classroom_board_note(db, session_id, board_content)
                                if img_url:
                                    session_archive_service.save_image_as_document(db, session_id, title, img_url)
                            result_payload = {"status": "success", "image_url": img_url, "title": title}
                        except Exception as e:
                            logger.error(f"[ClassroomAgentService] search_image tool error: {e}")
                            result_payload = {"status": "error", "message": str(e)}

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

        # 3. Save full AI transcript to DB
        full_ai_response = "".join(ai_accumulated_text).strip()
        if db and session_id and full_ai_response:
            session_archive_service.save_classroom_transcript(db, session_id, "ai", full_ai_response)

            # 4. Trigger memory summarizer background task
            try:
                s_uuid = uuid.UUID(session_id)
                db_txs = db.query(SessionTranscript).filter(
                    SessionTranscript.session_id == s_uuid
                ).order_by(SessionTranscript.created_at.asc()).all()
                tx_dicts = [{"sender": t.sender, "text": t.text} for t in db_txs]
                if len(tx_dicts) >= 2:
                    asyncio.create_task(summarize_session_memory(s_uuid, db, tx_dicts))
            except Exception as m_err:
                logger.error(f"[ClassroomAgentService] Memory summarizer call failed: {m_err}")

        # Signal turn complete
        yield f"data: {json.dumps({'type': 'turn_complete'})}\n\n"

classroom_agent_service = ClassroomAgentService()
