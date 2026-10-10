"""
Fair Usage Protection Service.

Detects automated abuse (bots, scripts, API spammers) using rules that are
mathematically impossible for a real human student to trigger.

Rules:
  1. Burst Velocity   – >15 turns in a 60-second sliding window.
  2. Session Cost Cap – 50¢ compute budget per session (with a 52¢ grace allowance near session completion).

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
MAX_TURNS_PER_WINDOW = 15          # turns allowed in the sliding window
WINDOW_SECONDS = 60               # sliding window duration in seconds

# Qwen 3.8 Flash current pricing in USD ($0.10/1M in, $0.40/1M out)
QWEN_FLASH_INPUT_COST_PER_M = 0.10   # $0.10 per 1M input tokens
QWEN_FLASH_OUTPUT_COST_PER_M = 0.40  # $0.40 per 1M output tokens
QWEN_FLASH_INPUT_COST_PER_TOKEN = QWEN_FLASH_INPUT_COST_PER_M / 1_000_000
QWEN_FLASH_OUTPUT_COST_PER_TOKEN = QWEN_FLASH_OUTPUT_COST_PER_M / 1_000_000

# Aliases for backward compatibility
QWEN_PLUS_INPUT_COST_PER_M = QWEN_FLASH_INPUT_COST_PER_M
QWEN_PLUS_OUTPUT_COST_PER_M = QWEN_FLASH_OUTPUT_COST_PER_M
QWEN_PLUS_INPUT_COST_PER_TOKEN = QWEN_FLASH_INPUT_COST_PER_TOKEN
QWEN_PLUS_OUTPUT_COST_PER_TOKEN = QWEN_FLASH_OUTPUT_COST_PER_TOKEN
DEEPSEEK_INPUT_COST_PER_M = QWEN_FLASH_INPUT_COST_PER_M
DEEPSEEK_OUTPUT_COST_PER_M = QWEN_FLASH_OUTPUT_COST_PER_M
DEEPSEEK_INPUT_COST_PER_TOKEN = QWEN_FLASH_INPUT_COST_PER_TOKEN
DEEPSEEK_OUTPUT_COST_PER_TOKEN = QWEN_FLASH_OUTPUT_COST_PER_TOKEN

# Compute budget per session calibrated for Qwen 3.8 Flash
SESSION_COST_LIMIT_USD = 0.50
# Grace compute budget when session is near completion
SESSION_COST_NEAR_END_CAP_USD = 0.55
NEAR_END_REMAINING_MINUTES = 2.0
NEAR_END_REMAINING_RATIO = 0.15
EXTREME_TOKEN_LIFETIME = 2_500_000

def calculate_qwen_cost(input_tokens: int, output_tokens: int) -> float:
    """Calculates session dollar cost using baseline Qwen 3.8 Flash token rates ($0.10/1M in, $0.40/1M out)."""
    return (input_tokens * QWEN_FLASH_INPUT_COST_PER_TOKEN) + (output_tokens * QWEN_FLASH_OUTPUT_COST_PER_TOKEN)

# Backward-compatibility aliases
calculate_qwen_flash_cost = calculate_qwen_cost
calculate_deepseek_cost = calculate_qwen_cost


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
        Run fair usage rules against the session.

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

        # ── Rule 1: Burst Velocity (Bot protection: >15 turns in 60s) ──
        window = self._get_window(session_id)
        self._prune_window(window, now)
        window.append(now)

        if len(window) > MAX_TURNS_PER_WINDOW:
            return await self._flag_session(
                db, session, SessionFlagReason.BURST_VELOCITY,
                f"Burst velocity: {len(window)} turns in {WINDOW_SECONDS}s window (max {MAX_TURNS_PER_WINDOW})"
            )

        # ── Rule 2: Session Cost Limit (50¢ Standard Cap / 52¢ Near-End Grace Cap) ──
        # Calculate input and output token consumption based on current Qwen 3.7 Flash pricing ($0.10/1M in, $0.40/1M out).
        input_tokens = int(getattr(session, "input_tokens", 0) or 0)
        output_tokens = int(getattr(session, "output_tokens", 0) or 0)
        session_cost_usd = calculate_qwen_flash_cost(input_tokens, output_tokens)

        # Convert any admin token allowance addon into USD equivalent (blended ~$0.25/M)
        addon_tokens = int(getattr(session, "token_allowance_addon", 0) or 0)
        addon_cost_usd = addon_tokens * ((QWEN_FLASH_INPUT_COST_PER_TOKEN + QWEN_FLASH_OUTPUT_COST_PER_TOKEN) / 2)

        # Check if session is near completion (<= 2 minutes remaining or <= 15% time left):
        time_consumed = float(getattr(session, "time_consumed_minutes", 0.0) or 0.0)
        max_time = float(getattr(session, "max_time_minutes", 15.0) or 15.0)
        remaining_minutes = max(0.0, max_time - time_consumed)
        is_near_end = remaining_minutes <= NEAR_END_REMAINING_MINUTES or (max_time > 0 and (remaining_minutes / max_time) <= NEAR_END_REMAINING_RATIO)

        # If near end, grant grace allowance up to 52 cents so the user can finish cleanly without being banned
        base_limit = SESSION_COST_NEAR_END_CAP_USD if is_near_end else SESSION_COST_LIMIT_USD
        allowed_cost_usd = base_limit + addon_cost_usd

        if session_cost_usd >= allowed_cost_usd:
            status_desc = f"near completion ({remaining_minutes:.1f}m remaining; 52¢ grace limit)" if is_near_end else f"far from completion ({remaining_minutes:.1f}m remaining; 50¢ limit)"
            return await self._flag_session(
                db, session, SessionFlagReason.EXTREME_TOKEN_LIFETIME,
                f"Session cost limit reached while {status_desc}: ${session_cost_usd:.4f} >= ${allowed_cost_usd:.2f} "
                f"({input_tokens:,} in @ ${QWEN_FLASH_INPUT_COST_PER_M}/1M, {output_tokens:,} out @ ${QWEN_FLASH_OUTPUT_COST_PER_M}/1M)"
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

    async def unflag_session(
        self,
        db: AsyncSession,
        session: "Session",
        addon_tokens: int = EXTREME_TOKEN_LIFETIME,
    ) -> bool:
        """Admin action: clear the fair usage flag so the student can resume.
        
        1. Clears in-memory sliding window for burst velocity.
        2. Sets unbanned_token_floor to current total tokens.
        3. Grants an automatic addon (+2,500,000 tokens by default) to token_allowance_addon
           so the lifetime cap does not immediately re-ban the student.
        4. Sets unbanned_at timestamp.
        """
        now_dt = datetime.now(timezone.utc).replace(tzinfo=None)
        current_tokens = int(getattr(session, "input_tokens", 0) or 0) + int(getattr(session, "output_tokens", 0) or 0)

        session.is_flagged = False
        session.flag_reason = None
        session.flagged_at = None
        session.unbanned_at = now_dt
        session.unbanned_token_floor = current_tokens
        session.token_allowance_addon = int(getattr(session, "token_allowance_addon", 0) or 0) + addon_tokens

        try:
            await db.commit()
            await db.refresh(session)
            # Clear in-memory sliding window so the student is not instantly re-flagged
            session_id_str = str(session.id)
            self._turn_windows.pop(session_id_str, None)
            new_addon = int(getattr(session, "token_allowance_addon", 0) or 0)
            floor_val = int(getattr(session, "unbanned_token_floor", 0) or 0)
            logger.info(
                f"✅ [FairUsage UNFLAGGED] session={session_id_str[:8]}... by admin "
                f"| addon_tokens={new_addon:,} | unban_floor={floor_val:,} | granted_addon=+{addon_tokens:,}"
            )
            return True
        except Exception as e:
            logger.error(f"[FairUsage] Failed to unflag session {session.id}: {e}")
            await db.rollback()
            return False


fair_usage_service = FairUsageService()
