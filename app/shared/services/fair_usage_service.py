"""
Fair Usage Protection Service.

Detects automated abuse (bots, scripts, API spammers) using 3 rules that are
mathematically impossible for a real human student to trigger.

Rules:
  1. Burst Velocity   – >15 turns in a 60-second sliding window.
  2. Timer Evasion    – >600k tokens consumed with <5 minutes timer elapsed (headless bot).
  3. Extreme Lifetime – A single session exceeds 2,000,000 total tokens.

Flagged sessions are paused (not deleted). Admins can unfreeze with one click.
"""

import logging
from collections import deque
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Optional, Tuple

if TYPE_CHECKING:
    from app.models.session import Session

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.enums import SessionFlagReason
from app.core.config import get_settings

logger = logging.getLogger(__name__)

# ── Configurable thresholds (safe defaults, override via .env if needed) ──
MAX_TURNS_PER_WINDOW = 15          # turns allowed in the sliding window (raised from 8)
WINDOW_SECONDS = 60               # sliding window duration in seconds
# With extracted-text caching, a real student reading the same PDF pages multiple
# times costs ~10k-30k tokens per session (cache hits are free). 150k is well above
# any legitimate single-session usage and only catches bots spraying novel page ranges.
TIMER_EVASION_TOKEN_FLOOR = 150_000  # tokens needed before timer-evasion check fires (lowered from 600k, now that PDF caching is active)
TIMER_EVASION_MAX_MINUTES = 5.0   # if time_consumed < this with TIMER_EVASION_TOKEN_FLOOR+ tokens → bot
EXTREME_TOKEN_LIFETIME = 2_000_000  # max total tokens per session before flag


class FairUsageService:
    """
    Enforces fair usage policies on classroom sessions.

    Maintains a lightweight in-memory sliding window of turn timestamps per
    session. All checks are O(1) amortised.
    """

    def __init__(self) -> None:
        # In-memory sliding window per session: { session_id_str: deque[float] }
        self._turn_windows: dict[str, deque[float]] = {}

    def _get_window(self, session_id: str) -> deque[float]:
        """Get or create the sliding window deque for a session."""
        if session_id not in self._turn_windows:
            self._turn_windows[session_id] = deque()
        return self._turn_windows[session_id]

    def _prune_window(self, window: deque[float], now: float) -> None:
        """Remove timestamps older than WINDOW_SECONDS from the front."""
        cutoff = now - WINDOW_SECONDS
        while window and window[0] < cutoff:
            window.popleft()

    def cleanup_session(self, session_id: str) -> None:
        """Free memory for a completed/ended session."""
        self._turn_windows.pop(session_id, None)

    async def check_fair_usage(
        self,
        db: AsyncSession,
        session: "Session",
    ) -> Tuple[bool, Optional[SessionFlagReason]]:
        """
        Run all 3 fair usage rules against the session.

        Returns:
            (is_allowed, violation_reason)
            - (True, None) if the turn is allowed.
            - (False, SessionFlagReason.XXX) if violated and session is flagged.

        Side effects:
            If a violation is detected, session.is_flagged, flag_reason, and
            flagged_at are set in-place and committed to the database.
        """
        # Already flagged – short-circuit
        if session.is_flagged:
            return (False, SessionFlagReason(session.flag_reason) if session.flag_reason else SessionFlagReason.BURST_VELOCITY)

        session_id = str(session.id)
        now = datetime.now(timezone.utc).timestamp()

        # ── Rule 1: Burst Velocity ──
        window = self._get_window(session_id)
        self._prune_window(window, now)
        window.append(now)

        if len(window) > MAX_TURNS_PER_WINDOW:
            return await self._flag_session(
                db, session, SessionFlagReason.BURST_VELOCITY,
                f"Burst velocity: {len(window)} turns in {WINDOW_SECONDS}s window (max {MAX_TURNS_PER_WINDOW})"
            )

        # ── Rule 2: Timer Evasion ──
        # Only fires when an extreme number of tokens have been consumed (>600k)
        # with almost no timer elapsed, which is impossible for a real human
        # (a PDF read legitimately generates ~250k input tokens; this rule targets
        # automated bots that spam thousands of API calls with no session time).
        total_tokens = (session.input_tokens or 0) + (session.output_tokens or 0)
        if total_tokens > TIMER_EVASION_TOKEN_FLOOR and (session.time_consumed_minutes or 0) < TIMER_EVASION_MAX_MINUTES:
            return await self._flag_session(
                db, session, SessionFlagReason.TIMER_EVASION,
                f"Timer evasion: {total_tokens:,} tokens consumed but only "
                f"{(session.time_consumed_minutes or 0):.1f}m timer elapsed (threshold: {TIMER_EVASION_TOKEN_FLOOR:,} tokens / {TIMER_EVASION_MAX_MINUTES}m)"
            )

        # ── Rule 3: Extreme Token Lifetime ──
        if total_tokens > EXTREME_TOKEN_LIFETIME:
            return await self._flag_session(
                db, session, SessionFlagReason.EXTREME_TOKEN_LIFETIME,
                f"Extreme token lifetime: {total_tokens:,} tokens (cap {EXTREME_TOKEN_LIFETIME:,})"
            )

        return (True, None)

    async def _flag_session(
        self,
        db: AsyncSession,
        session: "Session",
        reason: SessionFlagReason,
        log_message: str,
    ) -> Tuple[bool, SessionFlagReason]:
        """Mark session as flagged in DB and log the violation."""
        session.is_flagged = True
        session.flag_reason = reason.value
        session.flagged_at = datetime.now(timezone.utc).replace(tzinfo=None)
        try:
            await db.commit()
        except Exception as e:
            logger.error(f"[FairUsage] Failed to commit flag for session {session.id}: {e}")
            await db.rollback()

        logger.warning(
            f"🚩 [FairUsage FLAGGED] session={str(session.id)[:8]}... | "
            f"user={session.user_id} | reason={reason.value} | {log_message}"
        )
        return (False, reason)

    async def unflag_session(self, db: AsyncSession, session: "Session") -> bool:
        """Admin action: clear the fair usage flag so the student can resume.
        
        CRITICAL: Also clears the in-memory sliding window for this session.
        Without this, the session would be immediately re-flagged on the very
        next turn because the accumulated window timestamps would still be present.
        """
        session.is_flagged = False
        session.flag_reason = None
        session.flagged_at = None
        try:
            await db.commit()
            # Clear in-memory sliding window so the student is not instantly re-flagged
            session_id_str = str(session.id)
            self._turn_windows.pop(session_id_str, None)
            logger.info(f"✅ [FairUsage UNFLAGGED] session={session_id_str[:8]}... by admin (window cleared)")
            return True
        except Exception as e:
            logger.error(f"[FairUsage] Failed to unflag session {session.id}: {e}")
            await db.rollback()
            return False


fair_usage_service = FairUsageService()
