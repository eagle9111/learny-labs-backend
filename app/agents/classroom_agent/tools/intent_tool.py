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

    # Wire into Relational Learner Model (BKT Mastery Engine & Structured Misconceptions)
    if db and session_id:
        try:
            from app.models.session import Session as SessionModel
            from app.shared.services.mastery_engine_service import mastery_engine_service
            s_uuid = uuid.UUID(session_id)
            sess_res = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            sess_obj = sess_res.scalars().first()
            if sess_obj and sess_obj.user_id:
                topic_name = str(sess_obj.name or "General Topic")
                concept = await mastery_engine_service.get_or_create_concept(
                    db,
                    name=topic_name,
                    subject="general",
                    difficulty=0.5
                )

                # 1. Update BKT attempt if understanding observation is conclusive
                u_clean = str(understanding).lower()
                is_correct: bool | None = None
                if any(pos in u_clean for pos in ["confident", "mastered", "correct", "good"]):
                    is_correct = True
                elif any(neg in u_clean for neg in ["struggling", "confused", "incorrect", "stuck", "error", "lost"]):
                    is_correct = False

                if is_correct is not None:
                    await mastery_engine_service.record_attempt(
                        db,
                        user_id=sess_obj.user_id,
                        concept_id=concept.id,
                        is_correct=is_correct
                    )

                # 2. Record structured misconception in relational table
                if misconception and str(misconception).strip() and misconception.lower() not in ["none", "none.", ""]:
                    await mastery_engine_service.record_misconception(
                        db,
                        user_id=sess_obj.user_id,
                        session_id=s_uuid,
                        misconception_name=str(misconception).strip(),
                        context_observed=insight or None,
                        concept_id=concept.id
                    )
        except Exception as m_err:
            logger.debug(f"[IntentHandler] Learner model observation recording error: {m_err}")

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

