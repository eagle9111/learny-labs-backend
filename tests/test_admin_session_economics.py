import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from app.models.session import Session
from app.models.user import User
from app.common.enums import OrgUserRole
from app.shared.services.admin_session_service import get_admin_session_economics


@pytest.mark.asyncio
async def test_get_admin_session_economics_calculation():
    mock_db = AsyncMock()
    user_id = uuid.uuid4()
    session_id_1 = uuid.uuid4()
    session_id_2 = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="alex@learny.com",
        full_name="Alex Researcher",
        role=OrgUserRole.STUDENT,
        is_active=True,
    )

    # Session 1: 30 minutes, 10,000 input tokens, 2,000 output tokens
    # With full_hour_cost = $1.00 -> 30 mins benchmark = $0.50
    # Input cost: 10,000 * (0.14 / 1,000,000) = 0.0014
    # Output cost: 2,000 * (0.28 / 1,000,000) = 0.00056
    # Total tokens cost: 0.00196
    # Net margin: 0.50 - 0.00196 = +0.49804 (profitable = True)
    session_1 = Session(
        id=session_id_1,
        user_id=user_id,
        name="Quantum Physics Intro",
        input_tokens=10000,
        output_tokens=2000,
        time_consumed_minutes=30.0,
        user=mock_user,
    )

    # Session 2: 1 minute, 500,000 input tokens, 200,000 output tokens
    session_2 = Session(
        id=session_id_2,
        user_id=user_id,
        name="Massive Token Drain",
        input_tokens=500000,
        output_tokens=200000,
        time_consumed_minutes=1.0,
        user=mock_user,
    )

    count_res = MagicMock()
    count_res.scalar.return_value = 2

    sessions_res = MagicMock()
    sessions_res.scalars.return_value.all.return_value = [session_1, session_2]

    mock_db.execute.side_effect = [count_res, sessions_res]

    result = await get_admin_session_economics(
        db=mock_db,
        input_cost_per_m=0.14,
        output_cost_per_m=0.28,
        full_hour_session_cost=1.0,
        page=1,
        page_size=15,
    )

    assert result.total == 2
    assert len(result.items) == 2
    
    item_1 = result.items[0]
    assert item_1.id == session_id_1
    assert item_1.name == "Quantum Physics Intro"
    assert item_1.user_email == "alex@learny.com"
    assert item_1.time_consumed_minutes == 30.0
    assert item_1.input_tokens == 10000
    assert item_1.output_tokens == 2000
    assert item_1.total_tokens == 12000
    assert abs(item_1.tokens_cost - 0.00196) < 1e-5
    assert item_1.expected_session_value == 0.5
    assert item_1.is_profitable is True
    assert item_1.net_margin > 0

    item_2 = result.items[1]
    assert item_2.id == session_id_2
    assert item_2.name == "Massive Token Drain"
    assert item_2.input_tokens == 500000
    assert item_2.output_tokens == 200000


@pytest.mark.asyncio
async def test_get_admin_session_economics_loss_scenario():
    mock_db = AsyncMock()
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="lossmaker@learny.com",
        full_name="Loss Maker",
        role=OrgUserRole.STUDENT,
        is_active=True,
    )

    # 10 minutes session with huge token consumption and low hour rate
    session = Session(
        id=session_id,
        user_id=user_id,
        name="Expensive Session",
        input_tokens=1_000_000,
        output_tokens=500_000,
        time_consumed_minutes=10.0,
        user=mock_user,
    )

    count_res = MagicMock()
    count_res.scalar.return_value = 1

    sessions_res = MagicMock()
    sessions_res.scalars.return_value.all.return_value = [session]

    mock_db.execute.side_effect = [count_res, sessions_res]

    # Rates: $1.00 / 1M input, $2.00 / 1M output, $0.50 / hour
    # 1M input = $1.00
    # 500K output = $1.00
    # tokens_cost = $2.00
    # expected_value = (10 / 60) * 0.50 = $0.0833
    # net_margin = 0.0833 - 2.00 = -1.9167
    # is_profitable = False
    result = await get_admin_session_economics(
        db=mock_db,
        input_cost_per_m=1.0,
        output_cost_per_m=2.0,
        full_hour_session_cost=0.5,
        page=1,
        page_size=15,
    )

    assert result.total == 1
    assert result.profitable_count == 0
    assert result.loss_count == 1
    item = result.items[0]
    assert item.tokens_cost == 2.0
    assert item.is_profitable is False
    assert item.net_margin < 0
