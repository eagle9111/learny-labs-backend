import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from app.common.enums import SessionFlagReason
from app.shared.services.fair_usage_service import FairUsageService


@pytest.fixture
def mock_session():
    s = MagicMock()
    s.id = uuid.uuid4()
    s.user_id = uuid.uuid4()
    s.is_flagged = False
    s.flag_reason = None
    s.flagged_at = None
    s.time_consumed_minutes = 10.0
    s.input_tokens = 6000
    s.output_tokens = 4000
    s.auto_ping_count = 0
    s.unbanned_token_floor = 0
    s.token_allowance_addon = 0
    s.unbanned_at = None
    return s


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.refresh = AsyncMock()
    return db


@pytest.mark.asyncio
async def test_fair_usage_normal_pace(mock_session, mock_db):
    service = FairUsageService()
    # 3 normal turns
    for _ in range(3):
        allowed, reason = await service.check_fair_usage(mock_db, mock_session)
        assert allowed is True
        assert reason is None
    assert mock_session.is_flagged is False


@pytest.mark.asyncio
async def test_fair_usage_burst_detection(mock_session, mock_db):
    service = FairUsageService()

    # Simulate 15 quick turns (at the threshold)
    for _ in range(15):
        allowed, reason = await service.check_fair_usage(mock_db, mock_session)
        assert allowed is True

    # 16th turn triggers burst violation
    allowed, reason = await service.check_fair_usage(mock_db, mock_session)
    assert allowed is False
    assert reason == SessionFlagReason.BURST_VELOCITY
    assert mock_session.is_flagged is True


@pytest.mark.asyncio
async def test_fair_usage_near_end_grace_allowance(mock_session, mock_db):
    service = FairUsageService()
    # 2.7M in ($0.27) + 0.6M out ($0.24) = $0.51 (Qwen 3.7 Flash @ $0.10/1M in, $0.40/1M out)
    mock_session.input_tokens = 2_700_000
    mock_session.output_tokens = 600_000
    mock_session.max_time_minutes = 15.0

    # Case A: Near completion (14.0m consumed, 1.0m remaining <= 2.0m) -> Grace up to $0.52 applies -> NOT BANNED!
    mock_session.time_consumed_minutes = 14.0
    allowed, reason = await service.check_fair_usage(mock_db, mock_session)
    assert allowed is True
    assert reason is None
    assert mock_session.is_flagged is False

    # Case B: Far from completion (5.0m consumed, 10.0m remaining > 2.0m) -> Standard $0.50 cap applies -> BANNED!
    mock_session.time_consumed_minutes = 5.0
    allowed, reason = await service.check_fair_usage(mock_db, mock_session)
    assert allowed is False
    assert reason == SessionFlagReason.EXTREME_TOKEN_LIFETIME
    assert mock_session.is_flagged is True


@pytest.mark.asyncio
async def test_fair_usage_extreme_tokens(mock_session, mock_db):
    service = FairUsageService()
    # 3M in ($0.30) + 0.7M out ($0.28) = $0.58 > both $0.50 and $0.52 thresholds
    mock_session.input_tokens = 3_000_000
    mock_session.output_tokens = 700_000
    mock_session.time_consumed_minutes = 14.0  # Even near end, $0.58 exceeds $0.52 grace limit
    mock_session.max_time_minutes = 15.0

    allowed, reason = await service.check_fair_usage(mock_db, mock_session)
    assert allowed is False
    assert reason == SessionFlagReason.EXTREME_TOKEN_LIFETIME
    assert mock_session.is_flagged is True


@pytest.mark.asyncio
async def test_fair_usage_unflag(mock_session, mock_db):
    service = FairUsageService()
    mock_session.is_flagged = True
    mock_session.flag_reason = SessionFlagReason.BURST_VELOCITY.value

    success = await service.unflag_session(mock_db, mock_session)
    assert success is True
    assert mock_session.is_flagged is False
    assert mock_session.flag_reason is None
    assert mock_session.flagged_at is None
