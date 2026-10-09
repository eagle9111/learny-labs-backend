import logging
import re
import uuid
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.models.session import Session as SessionModel
from app.models.session_lesson_plan import SessionLessonPlan

logger = logging.getLogger(__name__)

MAX_LEARNING_GOAL_LENGTH = 300


MAX_SESSION_LABEL_LENGTH = 80


def sanitize_session_label(raw: Any) -> str:
    """Collapses whitespace, strips control characters/markup brackets and caps length."""
    text = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_SESSION_LABEL_LENGTH].strip()


def sanitize_learning_goal(raw: Any) -> str:
    """Collapses whitespace, strips control characters/markup brackets and caps length."""
    text = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_LEARNING_GOAL_LENGTH].strip()


async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    raw_goal = fn_args.get("new_learning_goal") or fn_args.get("learning_goal") or fn_args.get("goal")
    raw_title = fn_args.get("new_session_title") or fn_args.get("session_title") or fn_args.get("title")
    user_confirmed = bool(fn_args.get("user_confirmed", False))
    
    new_goal = sanitize_learning_goal(raw_goal)
    if not new_goal:
        return {"status": "error", "message": "A non-empty learning goal is required."}, []
    
    if not user_confirmed:
        return {
            "status": "error",
            "message": "Permission required: You MUST explicitly ask the student for confirmation before changing the session learning goal."
        }, []

    if not db or not session_id:
        return {"status": "error", "message": "Missing database session context."}, []

    try:
        s_uuid = uuid.UUID(str(session_id))
        session_obj = await db.get(SessionModel, s_uuid)
        if not session_obj:
            return {"status": "error", "message": "Session not found."}, []

        old_goal = session_obj.learning_goal
        old_title = session_obj.name
        session_obj.learning_goal = new_goal

        # Synchronously update session title to keep sidebar clean and matched to the new aim
        new_title = sanitize_session_label(raw_title) if raw_title else sanitize_session_label(new_goal[:60])
        if new_title:
            session_obj.name = new_title

        # Refresh or invalidate current lesson plan so curriculum adapts to the new aim
        try:
            res_plan = await db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
            plan = res_plan.scalars().first()
            if plan:
                plan.current_step = 0
        except Exception as p_err:
            logger.debug(f"[UpdateLearningGoalExecutor] Lesson plan step reset notice: {p_err}")

        # Sync SessionMemory topics_pending if memory exists
        try:
            from app.models.session_memory import SessionMemory
            res_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
            mem = res_mem.scalars().first()
            if mem:
                mem.topics_pending = new_goal
        except Exception as m_err:
            logger.debug(f"[UpdateLearningGoalExecutor] SessionMemory sync notice: {m_err}")

        await db.commit()
        logger.info(f"🎯 [Learning Goal & Title Updated] session={session_id[:8]} | old_goal='{old_goal}' -> new_goal='{new_goal}' | title='{session_obj.name}'")

        sse_chunks = [
            format_sse("session_goal_updated", learning_goal=new_goal),
            format_sse("session_label_updated", label=session_obj.name),
            format_sse("agent_pipeline_log", step="tool_exec", tool_name="update_learning_goal", label="Session aim & title updated")
        ]

        return {
            "status": "success",
            "previous_learning_goal": old_goal,
            "new_learning_goal": new_goal,
            "previous_session_title": old_title,
            "new_session_title": session_obj.name
        }, sse_chunks

    except Exception as e:
        await db.rollback()
        logger.error(f"[UpdateLearningGoalExecutor] Failed to update learning goal: {e}")
        return {"status": "error", "message": f"Could not update learning goal: {e}"}, []
