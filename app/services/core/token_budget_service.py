import logging
from datetime import datetime, timezone, timedelta
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from app.models.session import Session as SessionModel
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Default daily token budget per user (configurable via env)
DEFAULT_DAILY_TOKEN_BUDGET = 200_000_000

# Max auto pings (idle_ping calls) allowed per session in Auto mode
MAX_AUTO_PINGS_PER_SESSION = 600


class TokenBudgetService:
    """Enforces per-user daily token budgets and per-session auto ping caps."""

    # In-memory auto ping counters keyed by session_id.
    # Reset naturally when the server restarts or session ends.
    _auto_ping_counts: dict[str, int] = {}

    @staticmethod
    async def get_user_daily_tokens(db: AsyncSession, user_id) -> int:
        """Sum all input_tokens + output_tokens for sessions created today by this user."""
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0, tzinfo=None
        )
        result = await db.execute(
            select(
                func.coalesce(func.sum(SessionModel.input_tokens), 0)
                + func.coalesce(func.sum(SessionModel.output_tokens), 0)
            ).filter(
                SessionModel.user_id == user_id,
                SessionModel.created_at >= today_start,
            )
        )
        total = result.scalar() or 0
        return int(total)

    @staticmethod
    def get_daily_budget() -> int:
        """Read budget from env or use default."""
        try:
            settings = get_settings()
            budget = getattr(settings, "DAILY_TOKEN_BUDGET", None)
            if budget:
                return int(budget)
        except Exception:
            pass
        return DEFAULT_DAILY_TOKEN_BUDGET

    @classmethod
    async def check_budget(cls, db: AsyncSession, user_id) -> tuple[bool, int, int]:
        """
        Returns (is_allowed, used_tokens, budget).
        is_allowed is False if the user has exceeded their daily budget.
        """
        budget = cls.get_daily_budget()
        used = await cls.get_user_daily_tokens(db, user_id)
        return (used < budget, used, budget)

    @classmethod
    def increment_auto_ping(cls, session_id: str) -> tuple[bool, int]:
        """
        Increments the auto ping counter for a session.
        Returns (is_allowed, current_count).
        is_allowed is False if the session has exceeded MAX_AUTO_PINGS_PER_SESSION.
        """
        current = cls._auto_ping_counts.get(session_id, 0)
        if current >= MAX_AUTO_PINGS_PER_SESSION:
            return (False, current)
        cls._auto_ping_counts[session_id] = current + 1
        return (True, current + 1)

    @classmethod
    def reset_auto_ping(cls, session_id: str) -> None:
        """Reset the auto ping counter for a session (e.g., on user speech)."""
        cls._auto_ping_counts.pop(session_id, None)


token_budget_service = TokenBudgetService()
