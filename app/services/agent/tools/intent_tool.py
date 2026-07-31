import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.agent.streaming.sse_formatter import format_sse

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    understanding = fn_args.get("student_understanding", "partial")
    state = fn_args.get("perceived_state", "engaged")
    insight = fn_args.get("insight", "")
    
    logger.info(f"[Agent Pipeline] [STEP 1 Intent Analyzed] Understanding: '{understanding}' | State: '{state}' | Insight: '{insight}'")
    
    sse_chunks = [
        format_sse('student_intent_update', understanding=understanding, state=state, insight=insight)
    ]
    
    return {"status": "success", "result": "student intent recorded"}, sse_chunks
