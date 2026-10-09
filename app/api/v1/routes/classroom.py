import json
import logging
import uuid

logger = logging.getLogger(__name__)
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from pydantic import BaseModel, Field
from app.db.connection import SessionLocal, get_db
from app.models.session import Session as SessionModel
from app.models.user import User
from app.security.dependencies import get_current_user
from app.agents.classroom_agent.services.prompt_builder import tutor_prompt_builder
from app.agents.classroom_agent.services.classroom_agent_service import classroom_agent_service
from app.agents.classroom_agent.tools import get_tutor_agent_tools
from app.core.config import get_settings
from app.core.rate_limiter import limiter
from app.shared.services.token_budget_service import token_budget_service
from app.shared.services.fair_usage_service import fair_usage_service

router = APIRouter()

from typing import Optional
from app.schemas.simulation_feedback import SimulationFeedback
from app.shared.services.simulation_feedback_service import build_simulation_feedback_context

class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000, description="The user prompt with length limit for cost control")
    gender: Optional[str] = Field(None, max_length=50)
    simulation_feedback: list[SimulationFeedback] = Field(default_factory=list, max_length=4)

@router.post("/{session_id}/chat")
@limiter.limit("300/minute")
async def stream_classroom_chat_interaction(
    session_id: str,
    chat_data: ChatRequest,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    logger.info(f"📨 [Classroom /chat] session={session_id[:8]}... user={current_user.id} prompt='{chat_data.message[:70]}'")
    settings = get_settings()
    if not settings.QWEN_API_KEY and not settings.DEEPSEEK_API_KEY and not settings.GEMINI_API_KEY:
        logger.error(f"[Classroom /chat] ❌ Missing LLM API keys: No QWEN_API_KEY, DEEPSEEK_API_KEY, or GEMINI_API_KEY configured.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No LLM API key (QWEN_API_KEY, DEEPSEEK_API_KEY, GEMINI_API_KEY) is configured in backend .env file"
        )

    try:
        session_uuid = uuid.UUID(session_id)
    except Exception as e:
        logger.error(f"[Classroom /chat] ❌ Invalid UUID for session_id {session_id}: {e}")
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session_id format")

    msg_type = (
        "SESSION_START" if chat_data.message.startswith("[SESSION_START")
        else "SESSION_RESUME" if chat_data.message.startswith("[SESSION_RESUME")
        else "IDLE_PING" if chat_data.message.startswith("[IDLE_PING")
        else "QUIZ_RESPONSE" if chat_data.message.startswith("[QUIZ RESPONSE")
        else "USER_CHAT"
    )
    msg_preview = chat_data.message[:80] + "..." if len(chat_data.message) > 80 else chat_data.message
    logger.info(f"📨 [Classroom /chat Received] type={msg_type} | session={session_id[:8]} | user={current_user.email} | len={len(chat_data.message)} | prompt='{msg_preview}'")

    # Perform pre-checks with a transient session that closes immediately before streaming begins
    async with SessionLocal() as db:
        result = await db.execute(
            select(SessionModel)
            .options(
                selectinload(SessionModel.project),
                selectinload(SessionModel.board_notes)
            )
            .filter(SessionModel.id == session_uuid)
        )
        db_session = result.scalars().first()

        if not db_session:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Session not found"
            )

        if db_session.user_id != current_user.id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not authorized to access this session"
            )

        if db_session.time_consumed_minutes >= db_session.max_time_minutes:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Session completed"
            )

        # Fair usage protection – check for automated abuse patterns
        if db_session.is_flagged:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="FAIR_USAGE_PAUSED"
            )
        fu_allowed, fu_reason = await fair_usage_service.check_fair_usage(db, db_session)
        if not fu_allowed:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="FAIR_USAGE_PAUSED"
            )

        # Per-user daily token budget enforcement
        is_allowed, used_tokens, budget = await token_budget_service.check_budget(db, current_user.id)
        if not is_allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily token budget exceeded ({used_tokens:,}/{budget:,}). Please try again tomorrow."
            )

        # Reset auto ping counter since user actively spoke
        await token_budget_service.reset_auto_ping_db(db, db_session)

        from app.models.session_memory import SessionMemory

        result_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == db_session.id))
        session_memory = result_mem.scalars().first()
        if not session_memory:
            goal = db_session.learning_goal

            session_memory = SessionMemory(
                session_id=db_session.id,
                topics_mastered="None",
                topics_pending=goal or "Core principles",
                summary="New session started."
            )
            db.add(session_memory)
            await db.commit()
            await db.refresh(session_memory)

        # Use project-level tutor voice if available, fallback to request gender/voice
        tutor_voice = None
        if db_session.project and db_session.project.tutor_voice:
            tutor_voice = db_session.project.tutor_voice
        elif chat_data.gender:
            tutor_voice = chat_data.gender

        from app.agents.classroom_agent.services.board_command_service import is_clear_board_only
        if is_clear_board_only(chat_data.message):
            system_instruction = ''
            tools = []
        else:
            documents = None
            if db_session.project_id:
                from app.models.project_document import ProjectDocument
                result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == db_session.project_id))
                documents = result_docs.scalars().all()

            # Generate lesson plan if it doesn't exist (runs in isolated session with race-safety)
            from app.agents.classroom_agent.services.lesson_plan_service import lesson_plan_service
            lesson_plan_service.schedule_lesson_plan(session_id)

            system_instruction = await tutor_prompt_builder.build_system_prompt(db, session_id)
            system_instruction += build_simulation_feedback_context(chat_data.simulation_feedback)

            has_board_items = False
            try:
                from app.models.active_board_item import ActiveBoardItem
                res_b = await db.execute(select(ActiveBoardItem.id).filter(ActiveBoardItem.session_id == db_session.id).limit(1))
                has_board_items = bool(res_b.scalars().first())
            except Exception:
                has_board_items = False

            tools = get_tutor_agent_tools(
                has_documents=bool(documents),
                has_board_items=has_board_items,
                exclude_simulation=False
            )

    # DB connection is now returned to pool before SSE response streaming starts
    return StreamingResponse(
        classroom_agent_service.generate_classroom_stream_response(
            session_id=str(session_uuid),
            prompt=chat_data.message,
            system_instruction=system_instruction,
            tools=tools,
            gender=tutor_voice,
            user_id=str(current_user.id)
        ),
        media_type="text/event-stream"
    )

@router.post("/{session_id}/idle_ping")
@limiter.limit("20/minute")
async def trigger_proactive_idle_ping(
    session_id: str,
    request: Request,
    current_user: User = Depends(get_current_user)
):
    settings = get_settings()
    if not settings.QWEN_API_KEY and not settings.DEEPSEEK_API_KEY and not settings.GEMINI_API_KEY:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="No LLM API key (QWEN_API_KEY, DEEPSEEK_API_KEY, GEMINI_API_KEY) is configured in backend .env file"
        )

    try:
        session_uuid = uuid.UUID(session_id)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session_id format")

    session_lang_str = "en"
    tutor_voice_str = None

    async with SessionLocal() as db:
        result = await db.execute(
            select(SessionModel)
            .options(
                selectinload(SessionModel.project),
                selectinload(SessionModel.board_notes)
            )
            .filter(SessionModel.id == session_uuid)
        )
        db_session = result.scalars().first()
        
        if not db_session:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

        if db_session.user_id != current_user.id:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this session")

        if db_session.time_consumed_minutes >= db_session.max_time_minutes:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Session completed")

        # Fair usage protection
        if db_session.is_flagged:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="FAIR_USAGE_PAUSED")

        # Per-user daily token budget enforcement
        is_allowed, used_tokens, budget = await token_budget_service.check_budget(db, current_user.id)
        if not is_allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily token budget exceeded ({used_tokens:,}/{budget:,}). Please try again tomorrow."
            )

        from app.shared.services.cache_service import cache_service
        if await cache_service.get_active_turn(str(current_user.id)):
            raise HTTPException(status_code=409, detail='The tutor is working. Idle check-in skipped.')
        ping_allowed, ping_count = await token_budget_service.increment_auto_ping_db(db, db_session)
        if not ping_allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Auto mode ping limit reached for this session ({ping_count} pings). The student can still ask questions via chat."
            )

        if db_session.project:
            raw_lang = db_session.project.language or "en"
            session_lang_str = str(getattr(raw_lang, "value", raw_lang))
            raw_voice = db_session.project.tutor_voice
            tutor_voice_str = str(getattr(raw_voice, "value", raw_voice)) if raw_voice else None
            voice_lower = (tutor_voice_str or "").lower()
            if voice_lower.startswith(('ar-', 'ar_')) or 'arabic' in voice_lower or 'salma' in voice_lower or 'kareem' in voice_lower:
                session_lang_str = "ar"
            elif voice_lower.startswith(('es-', 'es_')) or 'spanish' in voice_lower or 'sharvard' in voice_lower:
                session_lang_str = "es"
            elif voice_lower.startswith(('fr-', 'fr_')) or 'french' in voice_lower or 'upmc' in voice_lower:
                session_lang_str = "fr"
            elif voice_lower.startswith(('de-', 'de_')) or 'german' in voice_lower or 'kerstin' in voice_lower:
                session_lang_str = "de"

    async def generate_static_idle_stream():
        from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
        from app.shared.services.tts_service import tts_service
        from app.agents.classroom_agent.services.classroom_dialogue_service import classroom_dialogue_service
        
        session_lang_code = classroom_dialogue_service.resolve_tts_language_code(session_lang_str)
        chosen_phrase = classroom_dialogue_service.get_random_idle_ping_phrase(session_lang_str)
        
        yield format_sse('ai_state', state='THINKING')
        yield format_sse('ai_state', state='SPEAKING')
        yield format_sse('transcript', sender='ai', text=chosen_phrase)
        
        try:
            audio_content = await tts_service.synthesize(chosen_phrase, session_lang_code, tutor_voice_str)
            if audio_content == "FALLBACK_TO_WEB_TTS":
                yield format_sse('audio_fallback', text=chosen_phrase)
            elif audio_content:
                yield format_sse('audio', audioContent=audio_content)
        except Exception as e:
            logger.warning(f"[IdlePing] Static TTS failed: {e}")
            yield format_sse('audio_fallback', text=chosen_phrase)
            
        yield format_sse('turn_complete')

    return StreamingResponse(
        generate_static_idle_stream(),
        media_type="text/event-stream"
    )

@router.get("/{session_id}/active_board_items")
async def get_active_board_items(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        session_uuid = uuid.UUID(session_id)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session_id format")

    result = await db.execute(
        select(SessionModel).filter(SessionModel.id == session_uuid)
    )
    db_session = result.scalars().first()
    
    if not db_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    if db_session.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized to access this session")

    from app.agents.classroom_agent.services.html_simulation_service import promote_saved_html_simulations
    await promote_saved_html_simulations(db, session_id)

    from app.models.active_board_item import ActiveBoardItem
    result_items = await db.execute(
        select(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == session_uuid,
            ActiveBoardItem.status == "visible"
        ).order_by(ActiveBoardItem.created_at.asc())
    )
    items = result_items.scalars().all()
    if any(item.content_type in ("text", "json_chart") for item in items):
        from app.agents.classroom_agent.services.board_manager_service import board_manager_service
        await board_manager_service.remove_legacy_placeholders(db, session_id)
        await db.commit()
        items = [item for item in items if item.status == "visible"]

    return [
        {
            "id": str(item.id),
            "content": item.content,
            "content_type": item.content_type,
            "priority": item.priority
        }
        for item in items
        if item.content and str(item.content).strip() and str(item.content).strip().lower() not in ("null", "undefined", "none", "{}", "[]")
    ]


class UpdateActiveBoardItemPayload(BaseModel):
    content: str


@router.delete("/{session_id}/active_board_items/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_active_board_item(
    session_id: str,
    item_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        session_uuid = uuid.UUID(session_id)
        item_uuid = uuid.UUID(item_id)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid UUID format")

    result = await db.execute(
        select(SessionModel).filter(SessionModel.id == session_uuid)
    )
    db_session = result.scalars().first()
    if not db_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if db_session.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    from app.models.active_board_item import ActiveBoardItem
    res_item = await db.execute(
        select(ActiveBoardItem).filter(
            ActiveBoardItem.id == item_uuid,
            ActiveBoardItem.session_id == session_uuid
        )
    )
    item = res_item.scalars().first()
    if item:
        item.status = "hidden"
        await db.commit()

    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.patch("/{session_id}/active_board_items/{item_id}", status_code=status.HTTP_200_OK)
async def update_active_board_item(
    session_id: str,
    item_id: str,
    payload: UpdateActiveBoardItemPayload,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    try:
        session_uuid = uuid.UUID(session_id)
        item_uuid = uuid.UUID(item_id)
    except Exception:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid UUID format")

    result = await db.execute(
        select(SessionModel).filter(SessionModel.id == session_uuid)
    )
    db_session = result.scalars().first()
    if not db_session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")
    if db_session.user_id != current_user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized")

    from app.models.active_board_item import ActiveBoardItem
    res_item = await db.execute(
        select(ActiveBoardItem).filter(
            ActiveBoardItem.id == item_uuid,
            ActiveBoardItem.session_id == session_uuid
        )
    )
    item = res_item.scalars().first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Item not found")

    item.content = payload.content
    await db.commit()
    return {"id": str(item.id), "status": "updated"}
