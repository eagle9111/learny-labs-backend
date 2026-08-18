import os
import logging
from typing import Any
from datetime import datetime, timezone
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.user_daily_token_usage import UserDailyTokenUsage
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# Default daily token budget per user (configurable via env)
DEFAULT_DAILY_TOKEN_BUDGET = 20_000

# Max auto pings (idle_ping calls) allowed per session in Auto mode
MAX_AUTO_PINGS_PER_SESSION = 600


class TokenBudgetService:
    """Enforces per-user daily token budgets using dedicated UserDailyTokenUsage table."""

    # In-memory auto ping counters keyed by session_id
    _auto_ping_counts: dict[str, int] = {}

    @staticmethod
    def get_daily_budget() -> int:
        """Read budget directly from env or settings or use default."""
        env_val = os.getenv("DAILY_TOKEN_BUDGET")
        if env_val:
            try:
                return int(env_val)
            except ValueError:
                pass
        try:
            settings = get_settings()
            budget = getattr(settings, "DAILY_TOKEN_BUDGET", None)
            if budget:
                return int(budget)
        except Exception:
            pass
        return DEFAULT_DAILY_TOKEN_BUDGET

    @classmethod
    async def get_or_create_today_usage(cls, db: AsyncSession, user_id) -> UserDailyTokenUsage:
        """
        Gets or creates the UserDailyTokenUsage record for (user_id, today_utc_date).
        Automatic reset happens when a new date starts (no background cron job needed).
        """
        today_date = datetime.now(timezone.utc).date()
        result = await db.execute(
            select(UserDailyTokenUsage).filter(
                UserDailyTokenUsage.user_id == user_id,
                UserDailyTokenUsage.date == today_date
            )
        )
        usage = result.scalars().first()
        if not usage:
            budget = cls.get_daily_budget()
            usage = UserDailyTokenUsage(
                user_id=user_id,
                date=today_date,
                used_tokens=0,
                input_tokens=0,
                output_tokens=0,
                daily_budget=budget
            )
            db.add(usage)
            try:
                await db.commit()
                await db.refresh(usage)
            except Exception as err:
                await db.rollback()
                logger.warning(f"[TokenBudgetService] Concurrent creation race condition resolved: {err}")
                res = await db.execute(
                    select(UserDailyTokenUsage).filter(
                        UserDailyTokenUsage.user_id == user_id,
                        UserDailyTokenUsage.date == today_date
                    )
                )
                usage = res.scalars().first()
        if usage is None:
            raise RuntimeError("Failed to retrieve or create UserDailyTokenUsage record")

        # Dynamically sync budget if env budget is higher than DB stored budget
        env_budget = cls.get_daily_budget()
        if int(getattr(usage, "daily_budget", 0)) < env_budget:
            usage.daily_budget = env_budget
            try:
                await db.commit()
                await db.refresh(usage)
            except Exception:
                pass

        return usage

    @classmethod
    async def record_tokens(cls, db: AsyncSession, user_id, input_tokens: int, output_tokens: int) -> UserDailyTokenUsage:
        """Records consumed input and output tokens into today's UserDailyTokenUsage table record."""
        usage = await cls.get_or_create_today_usage(db, user_id)
        current_input = int(getattr(usage, "input_tokens", 0) or 0)
        current_output = int(getattr(usage, "output_tokens", 0) or 0)
        new_input = current_input + input_tokens
        new_output = current_output + output_tokens
        usage.input_tokens = new_input
        usage.output_tokens = new_output
        usage.used_tokens = new_input + new_output
        await db.commit()
        await db.refresh(usage)
        return usage

    @classmethod
    async def get_user_daily_tokens(cls, db: AsyncSession, user_id) -> int:
        """Return total used tokens today for user."""
        usage = await cls.get_or_create_today_usage(db, user_id)
        return int(getattr(usage, "used_tokens", 0))

    @classmethod
    async def check_budget(cls, db: AsyncSession, user_id) -> tuple[bool, int, int]:
        """
        Returns (is_allowed, used_tokens, budget).
        is_allowed is False if the user has exceeded their daily budget.
        """
        usage = await cls.get_or_create_today_usage(db, user_id)
        used_tokens = int(getattr(usage, "used_tokens", 0))
        env_budget = cls.get_daily_budget()
        daily_budget = max(env_budget, int(getattr(usage, "daily_budget", 0)))
        if daily_budget > int(getattr(usage, "daily_budget", 0)):
            usage.daily_budget = daily_budget
            try:
                await db.commit()
            except Exception:
                pass
        is_allowed = used_tokens < daily_budget
        return (is_allowed, used_tokens, daily_budget)

    @classmethod
    async def increment_auto_ping_db(cls, db: AsyncSession, db_session: Any) -> tuple[bool, int]:
        """Increments the auto ping counter for a session in the database."""
        current = int(getattr(db_session, "auto_ping_count", 0) or 0)
        if current >= MAX_AUTO_PINGS_PER_SESSION:
            return (False, current)
        new_count = current + 1
        db_session.auto_ping_count = new_count
        try:
            await db.commit()
        except Exception:
            pass
        return (True, new_count)

    @classmethod
    async def reset_auto_ping_db(cls, db: AsyncSession, db_session: Any) -> None:
        """Reset the auto ping counter for a session in the database."""
        if getattr(db_session, "auto_ping_count", 0) > 0:
            db_session.auto_ping_count = 0
            try:
                await db.commit()
            except Exception:
                pass
        cls._auto_ping_counts.pop(str(db_session.id), None)

    @classmethod
    def increment_auto_ping(cls, session_id: str) -> tuple[bool, int]:
        """Increments the auto ping counter in memory fallback."""
        current = cls._auto_ping_counts.get(session_id, 0)
        if current >= MAX_AUTO_PINGS_PER_SESSION:
            return (False, current)
        cls._auto_ping_counts[session_id] = current + 1
        return (True, current + 1)

    @classmethod
    def reset_auto_ping(cls, session_id: str) -> None:
        """Reset the auto ping counter in memory fallback."""
        cls._auto_ping_counts.pop(session_id, None)


token_budget_service = TokenBudgetService()
