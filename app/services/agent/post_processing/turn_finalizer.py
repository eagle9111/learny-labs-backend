import asyncio
import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_transcript import SessionTranscript
from app.services.agent.session_archive_service import session_archive_service
from app.agent.memory_summarizer import summarize_session_memory

logger = logging.getLogger(__name__)

async def finalize_turn(
    db: AsyncSession | None,
    session_id: str,
    ai_accumulated_text: list[str]
):
    """
    Saves the full AI response and triggers the background memory summarizer if needed.
    """
    full_ai_response = "".join(ai_accumulated_text).strip()
    if db and session_id and full_ai_response:
        await session_archive_service.save_classroom_transcript(db, session_id, "ai", full_ai_response)
        
        try:
            s_uuid = uuid.UUID(session_id)
            result_txs = await db.execute(select(SessionTranscript).filter(
                SessionTranscript.session_id == s_uuid
            ).order_by(SessionTranscript.created_at.asc()))
            db_txs = result_txs.scalars().all()
            tx_dicts = [{"sender": t.sender, "text": t.text} for t in db_txs]
            
            from app.models.session import Session as SessionModel
            result_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session_obj = result_sess.scalars().first()
            is_time_up = False
            if session_obj:
                remaining = session_obj.max_time_minutes - session_obj.time_consumed_minutes
                if remaining <= 0:
                    is_time_up = True
            
            if (len(tx_dicts) >= 10 and len(tx_dicts) % 10 == 0) or is_time_up:
                asyncio.create_task(summarize_session_memory(s_uuid, tx_dicts))
        except Exception as m_err:
            logger.error(f"[ClassroomAgentService] Memory summarizer background task failed: {m_err}")
