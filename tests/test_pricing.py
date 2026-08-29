import pytest
import uuid
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.models.user import User, OrgUserRole
from app.models.pricing_plan import PricingPlan
from app.schemas.pricing_schema import PricingPlanCreate, PricingPlanUpdate
from app.shared.services.pricing_service import (
    calculate_estimates,
    is_sale_valid,
    create_pricing_plan,
    get_active_public_pricing_plans,
    update_pricing_plan,
    delete_pricing_plan,
)

def test_calculate_estimates():
    # 100 credits -> 1 hour 40 mins, 900 MCQs
    s_time, mcq = calculate_estimates(100)
    assert "1 Hour 40 Mins" in s_time
    assert "900 MCQ" in mcq

    # 300 credits -> 5 hours, 2,700 MCQs
    s_time, mcq = calculate_estimates(300)
    assert "5 Hours" in s_time
    assert "2,700 MCQ" in mcq


def test_is_sale_valid_with_duration():
    now = datetime.now(timezone.utc)

    # 1. Sale disabled
    plan_no_sale = PricingPlan(is_sale_active=False)
    assert is_sale_valid(plan_no_sale) is False

    # 2. Sale enabled without dates -> Always valid
    plan_always = PricingPlan(is_sale_active=True)
    assert is_sale_valid(plan_always) is True

    # 3. Sale enabled within valid dates -> Valid
    plan_active = PricingPlan(
        is_sale_active=True,
        sale_start_date=now - timedelta(days=1),
        sale_end_date=now + timedelta(days=2),
    )
    assert is_sale_valid(plan_active) is True

    # 4. Sale expired (end date in past) -> Invalid
    plan_expired = PricingPlan(
        is_sale_active=True,
        sale_start_date=now - timedelta(days=5),
        sale_end_date=now - timedelta(days=1),
    )
    assert is_sale_valid(plan_expired) is False

    # 5. Sale in future (start date in future) -> Invalid
    plan_future = PricingPlan(
        is_sale_active=True,
        sale_start_date=now + timedelta(days=1),
        sale_end_date=now + timedelta(days=3),
    )
    assert is_sale_valid(plan_future) is False


@pytest.mark.asyncio
async def test_create_and_public_pricing_plans():
    mock_db = AsyncMock()

    # Create plan with 20% discount
    create_dto = PricingPlanCreate(
        name="Flash Sale Pack",
        credits=500,
        price_usd=5.00,
        is_sale_active=True,
        sale_discount_percent=20,
        display_order=1,
        is_active=True,
    )

    created = await create_pricing_plan(mock_db, create_dto)
    assert created.credits == 500
    assert created.price_usd == 5.00
    assert created.sale_price_usd == 4.00
    assert created.sale_discount_percent == 20

    # Test public query excludes inactive
    active_plan = PricingPlan(
        id=uuid.uuid4(),
        name="Active Pack",
        credits=200,
        price_usd=2.00,
        is_active=True,
        is_sale_active=False,
        display_order=0,
    )
    mock_result = MagicMock()
    mock_result.scalars().all.return_value = [active_plan]
    mock_db.execute.return_value = mock_result

    public_plans = await get_active_public_pricing_plans(mock_db)
    assert len(public_plans) == 1
    assert public_plans[0].name == "Active Pack"
    assert public_plans[0].price == "$2"


@pytest.mark.asyncio
async def test_validate_checkout_pricing_zero_silent_overcharging():
    from fastapi import HTTPException
    from app.shared.services.pricing_service import validate_checkout_pricing
    mock_db = AsyncMock()

    plan_id = uuid.uuid4()
    now = datetime.now(timezone.utc)

    # Scenario 1: Sale is active ($1.00 instead of $1.50) -> User expects $1.00 -> Valid
    plan_on_sale = PricingPlan(
        id=plan_id,
        name="Starter Pack",
        credits=100,
        price_usd=1.50,
        is_active=True,
        is_sale_active=True,
        sale_price_usd=1.00,
        sale_end_date=now + timedelta(hours=2),
    )
    mock_result = MagicMock()
    mock_result.scalars().first.return_value = plan_on_sale
    mock_db.execute.return_value = mock_result

    res = await validate_checkout_pricing(mock_db, plan_id, expected_price_usd=1.00)
    assert res.is_valid is True
    assert res.charged_price_usd == 1.00

    # Scenario 2: Sale expired 1 minute ago (within 5-min grace period) -> Still honored
    plan_grace = PricingPlan(
        id=plan_id,
        name="Starter Pack",
        credits=100,
        price_usd=1.50,
        is_active=True,
        is_sale_active=True,
        sale_price_usd=1.00,
        sale_end_date=now - timedelta(minutes=1),
    )
    mock_result.scalars().first.return_value = plan_grace
    res_grace = await validate_checkout_pricing(mock_db, plan_id, expected_price_usd=1.00, grace_minutes=5)
    assert res_grace.is_valid is True
    assert res_grace.charged_price_usd == 1.00

    # Scenario 3: Sale expired 15 minutes ago (outside grace period) -> User expects $1.00
    # Rule B: Rejects with 409 Conflict informing the user of the $1.50 price!
    plan_expired = PricingPlan(
        id=plan_id,
        name="Starter Pack",
        credits=100,
        price_usd=1.50,
        is_active=True,
        is_sale_active=True,
        sale_price_usd=1.00,
        sale_end_date=now - timedelta(minutes=15),
    )
    mock_result.scalars().first.return_value = plan_expired

    with pytest.raises(HTTPException) as exc_info:
        await validate_checkout_pricing(mock_db, plan_id, expected_price_usd=1.00, grace_minutes=5)
    assert exc_info.value.status_code == 409
    assert "This promotional sale has just ended. The updated price is $1.50." in exc_info.value.detail
    assert "Please confirm before completing your purchase." in exc_info.value.detail
