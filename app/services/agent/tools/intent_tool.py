import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.agent.streaming.sse_formatter import format_sse

import uuid
from sqlalchemy.future import select
from app.models.session_memory import SessionMemory

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    understanding = fn_args.get("student_understanding", "partial")
    state = fn_args.get("perceived_state", "engaged")
    insight = fn_args.get("insight", "")
    misconception = fn_args.get("detected_misconception", "")
    pedagogy = fn_args.get("recommended_pedagogy", "step_by_step")
    
    logger.info(f"[Agent Pipeline] [STEP 1 Intent Analyzed] Understanding: '{understanding}' | State: '{state}' | Misconception: '{misconception}' | Pedagogy: '{pedagogy}'")
    
    # Persist misconception into SessionMemory if detected
    if misconception and str(misconception).strip() and db and session_id:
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
                    logger.info(f"[IntentTool] Saved new misconception to SessionMemory: '{misconception}'")
        except Exception as err:
            logger.error(f"[IntentTool] Failed to save misconception to SessionMemory: {err}")

    sse_chunks = [
        format_sse(
            'student_intent_update',
            understanding=understanding,
            state=state,
            insight=insight,
            detected_misconception=misconception,
            recommended_pedagogy=pedagogy
        )
    ]
    
    return {"status": "success", "result": "student intent recorded"}, sse_chunks
