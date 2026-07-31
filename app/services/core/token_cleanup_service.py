import random
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete
from app.models.token_blocklist import TokenBlocklist
from app.core.config import get_settings

settings = get_settings()

# 1-in-50 chance of running cleanup on each refresh call — keeps the table small
# without adding any external cron dependency
CLEANUP_PROBABILITY = 0.02


async def maybe_cleanup_blocklist(db: AsyncSession) -> None:
    """Probabilistically purge expired blocklist entries.
    
    Since refresh tokens expire after REFRESH_TOKEN_EXPIRE_DAYS,
    any blocklist row older than that is useless — the token
    would already be rejected by JWT signature verification.
    """
    if random.random() > CLEANUP_PROBABILITY:
        return

    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    await db.execute(delete(TokenBlocklist).where(TokenBlocklist.blocked_at < cutoff))
    await db.commit()
