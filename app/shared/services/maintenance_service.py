import logging
from datetime import datetime, timedelta, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import delete
from sqlalchemy.engine import CursorResult
from app.models.security_audit import SecurityAuditLog
from app.models.token_blocklist import TokenBlocklist
from app.core.config import get_settings

logger = logging.getLogger("learny.maintenance")
settings = get_settings()


async def cleanup_security_audit_logs(db: AsyncSession, retention_days: int = 90) -> int:
    """
    Purges security audit logs older than the retention threshold (default 90 days).
    Prevents infinite table growth while preserving required compliance and rate-limit audit history.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=retention_days)
    result = await db.execute(
        delete(SecurityAuditLog).where(SecurityAuditLog.created_at < cutoff)
    )
    purged_count = result.rowcount if isinstance(result, CursorResult) and result.rowcount is not None and result.rowcount > 0 else 0
    if purged_count > 0:
        logger.info(f"[Maintenance] Purged {purged_count} security audit logs older than {retention_days} days.")
    return purged_count


async def cleanup_token_blocklist(db: AsyncSession) -> int:
    """
    Purges expired token blocklist entries.
    Since refresh tokens expire after REFRESH_TOKEN_EXPIRE_DAYS, any blocklist row
    older than that is dead weight — the token is already rejected by JWT signature expiry.
    """
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    result = await db.execute(
        delete(TokenBlocklist).where(TokenBlocklist.blocked_at < cutoff)
    )
    purged_count = result.rowcount if isinstance(result, CursorResult) and result.rowcount is not None and result.rowcount > 0 else 0
    if purged_count > 0:
        logger.info(f"[Maintenance] Purged {purged_count} expired token blocklist entries.")
    return purged_count


async def run_periodic_maintenance(db: AsyncSession) -> dict:
    """
    Executes all scheduled database maintenance routines and commits cleanly.
    """
    try:
        audit_purged = await cleanup_security_audit_logs(db)
        token_purged = await cleanup_token_blocklist(db)
        await db.commit()
        return {
            "security_audit_logs_purged": audit_purged,
            "tokens_purged": token_purged,
        }
    except Exception as e:
        logger.error(f"[Maintenance] Periodic maintenance failed: {e}")
        await db.rollback()
        return {"error": str(e)}
