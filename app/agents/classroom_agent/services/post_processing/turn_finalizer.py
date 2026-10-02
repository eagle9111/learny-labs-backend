import asyncio
import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_transcript import SessionTranscript
from app.agents.classroom_agent.services.session_archive_service import session_archive_service
from app.agents.classroom_agent.services.memory_summarizer import summarize_session_memory
from app.common.text_sanitizer import sanitize_ai_text

logger = logging.getLogger(__name__)

# Bounded concurrency semaphore for background tasks (max 10 concurrent tasks per worker)
_bg_task_semaphore = asyncio.Semaphore(10)

async def _run_bounded_bg_task(coro):
    async with _bg_task_semaphore:
        try:
            await coro
        except Exception as e:
            logger.error(f"[Turn Finalizer] Bounded background task error: {e}")

async def finalize_turn(
    db: AsyncSession | None,
    session_id: str,
    ai_accumulated_text: list[str],
    input_tokens: int = 0,
    output_tokens: int = 0
):
    """
    Saves the full AI response, tracks tokens, and triggers the background memory summarizer if needed.
    """
    budget_info = None
    if db and session_id:
        try:
            s_uuid = uuid.UUID(session_id)
            from app.models.session import Session as SessionModel
            result_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session_obj = result_sess.scalars().first()
            if session_obj:
                session_obj.input_tokens = (session_obj.input_tokens or 0) + input_tokens
                session_obj.output_tokens = (session_obj.output_tokens or 0) + output_tokens
                await db.commit()

                from app.shared.services.token_budget_service import token_budget_service
                usage = await token_budget_service.record_tokens(db, session_obj.user_id, input_tokens, output_tokens)
                if usage:
                    env_budget = token_budget_service.get_daily_budget()
                    daily_budget = max(env_budget, int(getattr(usage, "daily_budget", 0)))
                    used = int(getattr(usage, "used_tokens", 0))
                    is_allowed = used < daily_budget
                    percentage = min(100.0, round((used / daily_budget * 100.0), 1)) if daily_budget > 0 else 0.0
                    budget_info = {
                        "used_tokens": used,
                        "daily_budget": daily_budget,
                        "percentage": percentage,
                        "is_locked": not is_allowed
                    }

                # Check if session data limit has been reached (50¢ threshold via Qwen rates)
                from app.shared.services.fair_usage_service import fair_usage_service
                await fair_usage_service.check_fair_usage(db, session_obj)
        except Exception as e:
            logger.error(f"[Turn Finalizer] Error updating tokens: {e}")

    full_ai_response = sanitize_ai_text("".join(ai_accumulated_text))
    if db and session_id and full_ai_response:
        await session_archive_service.save_classroom_transcript(
            db, session_id, "ai", full_ai_response, input_tokens=input_tokens, output_tokens=output_tokens
        )
        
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
            
            if (len(tx_dicts) >= 6 and len(tx_dicts) % 6 == 0) or is_time_up:
                asyncio.create_task(_run_bounded_bg_task(summarize_session_memory(s_uuid, tx_dicts)))
                
            if is_time_up:
                from app.agents.classroom_agent.services.session_report_service import session_report_service
                from app.db.connection import SessionLocal as AsyncSessionLocal
                async def generate_report_bg():
                    async with AsyncSessionLocal() as bg_db:
                        await session_report_service.generate_session_report(bg_db, session_id)
                asyncio.create_task(_run_bounded_bg_task(generate_report_bg()))
        except Exception as m_err:
            logger.error(f"[ClassroomAgentService] Background task failed in turn_finalizer: {m_err}")

    return budget_info
