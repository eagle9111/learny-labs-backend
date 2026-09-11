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
    return s


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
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

    # Simulate 8 quick turns (at the threshold)
    for _ in range(8):
        allowed, reason = await service.check_fair_usage(mock_db, mock_session)
        assert allowed is True

    # 9th turn triggers burst violation
    allowed, reason = await service.check_fair_usage(mock_db, mock_session)
    assert allowed is False
    assert reason == SessionFlagReason.BURST_VELOCITY
    assert mock_session.is_flagged is True


@pytest.mark.asyncio
async def test_fair_usage_timer_evasion(mock_session, mock_db):
    service = FairUsageService()
    mock_session.input_tokens = 150_000
    mock_session.output_tokens = 100_000
    mock_session.time_consumed_minutes = 2.0  # Under 5 mins

    allowed, reason = await service.check_fair_usage(mock_db, mock_session)
    assert allowed is False
    assert reason == SessionFlagReason.TIMER_EVASION
    assert mock_session.is_flagged is True


@pytest.mark.asyncio
async def test_fair_usage_extreme_tokens(mock_session, mock_db):
    service = FairUsageService()
    mock_session.input_tokens = 1_200_000
    mock_session.output_tokens = 900_000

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
