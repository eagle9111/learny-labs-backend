import logging
import re
import uuid
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.models.session import Session as SessionModel

logger = logging.getLogger(__name__)

MAX_SESSION_LABEL_LENGTH = 80


def sanitize_session_label(raw: Any) -> str:
    """Collapses whitespace, strips control characters/markup brackets and caps the length."""
    text = re.sub(r"[\x00-\x1f\x7f<>]", " ", str(raw or ""))
    text = re.sub(r"\s+", " ", text).strip()
    return text[:MAX_SESSION_LABEL_LENGTH].strip()


async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    label = sanitize_session_label(fn_args.get("label"))
    if not label:
        return {"status": "error", "message": "A non-empty label is required."}, []
    if not db or not session_id:
        return {"status": "error", "message": "Missing session context."}, []

    try:
        session_obj = await db.get(SessionModel, uuid.UUID(str(session_id)))
        if not session_obj:
            return {"status": "error", "message": "Session not found."}, []
        session_obj.name = label  # type: ignore[assignment]
        await db.commit()
        return {"status": "success", "label": label}, [format_sse("session_label_updated", label=label)]
    except Exception as e:
        await db.rollback()
        logger.error(f"[UpdateSessionLabelExecutor] Failed to update label: {e}")
        return {"status": "error", "message": "Could not update the session label."}, []
