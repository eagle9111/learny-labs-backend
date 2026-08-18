import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
import uuid
from sqlalchemy.future import select
from app.models.session_memory import SessionMemory

logger = logging.getLogger(__name__)

async def handle_intent_json(intent_data: dict[str, Any], db: AsyncSession | None, session_id: str) -> list[str]:
    understanding = intent_data.get("u") or intent_data.get("student_understanding", "confident")
    state = intent_data.get("s") or intent_data.get("perceived_state", "engaged")
    insight = intent_data.get("i") or intent_data.get("insight", "")
    misconception = intent_data.get("m") or intent_data.get("detected_misconception", "")
    pedagogy = intent_data.get("p") or intent_data.get("recommended_pedagogy", "step_by_step")
    
    logger.info(f"💡 [AI Intent] state='{state}' | understanding='{understanding}' | misconception='{misconception or 'none'}'")
    
    # Persist misconception into SessionMemory if detected
    if misconception and str(misconception).strip() and db and session_id and misconception.lower() not in ["none", "none.", ""]:
        try:
            s_uuid = uuid.UUID(session_id)
            res_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
            mem = res_mem.scalars().first()
            if mem:
                curr_misc = mem.detected_misconceptions or ""
                if misconception.lower() not in curr_misc.lower():
                    updated_misc = f"{curr_misc}; {misconception}".strip("; ") if curr_misc else misconception
                    mem.detected_misconceptions = updated_misc
                    await db.commit()
                    logger.info(f"[IntentHandler] Saved new misconception to SessionMemory: '{misconception}'")
        except Exception as err:
            logger.error(f"[IntentHandler] Failed to save misconception to SessionMemory: {err}")

    return [
        format_sse(
            'student_intent_update',
            understanding=understanding,
            state=state,
            insight=insight,
            detected_misconception=misconception,
            recommended_pedagogy=pedagogy
        )
    ]

