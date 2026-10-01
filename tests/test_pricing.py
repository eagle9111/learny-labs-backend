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
    calculate_dynamic_price,
    get_volume_discount_percent,
    calculate_mcq_credits,
    calculate_dashboard_credits,
    calculate_credits_for_usd,
    seed_default_pricing_plans_if_empty,
    DEFAULT_SEEDED_PLANS,
    is_sale_valid,
    create_pricing_plan,
    get_active_public_pricing_plans,
    update_pricing_plan,
    delete_pricing_plan,
)

def test_calculate_estimates():
    # 60 credits ($1.00) -> 1 Hour Live Session, 360 MCQs
    s_time, mcq = calculate_estimates(60)
    assert "1 Hour" in s_time
    assert "360 MCQ" in mcq

    # 100 credits -> 1 Hour 40 Mins Live Session, 600 MCQs
    s_time, mcq = calculate_estimates(100)
    assert "1 Hour 40 Mins" in s_time
    assert "600 MCQ" in mcq

    # 25 credits -> 25 Mins Live Session, 150 MCQs
    s_time, mcq = calculate_estimates(25)
    assert "25 Mins" in s_time
    assert "150 MCQ" in mcq

    # 210 credits (Plan 1: $3.50) -> 3 Hours 30 Mins, 1,260 MCQs
    s_time, mcq = calculate_estimates(210)
    assert "3 Hours 30 Mins" in s_time
    assert "1,260 MCQ" in mcq

    # 300 credits -> 5 Hours, 1,800 MCQs
    s_time, mcq = calculate_estimates(300)
    assert "5 Hours" in s_time
    assert "1,800 MCQ" in mcq

def test_calculate_dynamic_price():
    # 60 credits: $1.00/60 credits -> $1.00 (0% discount)
    assert calculate_dynamic_price(60) == 1.00
    assert get_volume_discount_percent(60) == 0

    # 120 credits: $2.00 (0% discount)
    assert calculate_dynamic_price(120) == 2.00
    assert get_volume_discount_percent(120) == 0

    # 300 credits: 3% volume discount -> $5.00 * 0.97 = $4.85
    assert calculate_dynamic_price(300) == 4.85
    assert get_volume_discount_percent(300) == 3

    # 500 credits: 5% volume discount -> 8.333 * 0.95 = $7.92
    assert calculate_dynamic_price(500) == 7.92
    assert get_volume_discount_percent(500) == 5

    # 1,000 credits: 8% volume discount -> 16.6667 * 0.92 = $15.33
    assert calculate_dynamic_price(1000) == 15.33
    assert get_volume_discount_percent(1000) == 8

    # 5,000 credits: 15% volume discount -> 83.3333 * 0.85 = $70.83
    assert calculate_dynamic_price(5000) == 70.83
    assert get_volume_discount_percent(5000) == 15

def test_calculate_mcq_credits():
    # 150 MCQs cost 25 credits. Must round up to max credits (ceiling, no decimals).
    assert calculate_mcq_credits(0) == 0
    assert calculate_mcq_credits(-5) == 0
    # 1 question: 1 * 25 / 150 = 0.166... -> ceiling is 1 credit
    assert calculate_mcq_credits(1) == 1
    # 6 questions: 6 * 25 / 150 = 1.0 -> 1 credit
    assert calculate_mcq_credits(6) == 1
    # 7 questions: 7 * 25 / 150 = 1.166... -> ceiling is 2 credits
    assert calculate_mcq_credits(7) == 2
    # 8 questions: 8 * 25 / 150 = 1.333... -> ceiling is 2 credits
    assert calculate_mcq_credits(8) == 2
    # 9 questions: 9 * 25 / 150 = 1.5 -> ceiling is 2 credits
    assert calculate_mcq_credits(9) == 2
    # 150 questions: exactly 25 credits
    assert calculate_mcq_credits(150) == 25
    # 151 questions: 25.166... -> 26 credits
    assert calculate_mcq_credits(151) == 26
    # Return type must strictly be integer
    assert isinstance(calculate_mcq_credits(8), int)

def test_calculate_dashboard_credits():
    # 1 credit = 1 minute live dashboard. Ceiling rounding to max credits.
    assert calculate_dashboard_credits(0) == 0
    assert calculate_dashboard_credits(-1) == 0
    assert calculate_dashboard_credits(1) == 1
    # Fractional minutes (e.g., 1.4 minutes -> 2 credits, no decimals)
    assert calculate_dashboard_credits(1.4) == 2
    assert calculate_dashboard_credits(1.01) == 2
    assert calculate_dashboard_credits(60) == 60
    assert isinstance(calculate_dashboard_credits(1.4), int)

def test_calculate_credits_for_usd():
    # 60 credits per $1.00
    assert calculate_credits_for_usd(0) == 0
    assert calculate_credits_for_usd(1.0) == 60
    assert calculate_credits_for_usd(3.5) == 210
    assert calculate_credits_for_usd(6.0) == 360
    assert calculate_credits_for_usd(28.0) == 1680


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


@pytest.mark.asyncio
async def test_pricing_plan_categories():
    from app.common.enums import PricingPlanCategory
    mock_db = AsyncMock()

    # 1. Create ORG plan
    org_dto = PricingPlanCreate(
        name="Campus Enterprise",
        credits=50000,
        price_usd=399.00,
        category=PricingPlanCategory.ORG,
        is_active=True,
    )
    created = await create_pricing_plan(mock_db, org_dto)
    assert created.category == "org"
    assert created.name == "Campus Enterprise"

    # 2. Public response maps category correctly
    user_plan = PricingPlan(
        id=uuid.uuid4(),
        name="User Pack",
        credits=100,
        price_usd=1.50,
        category="users",
        is_active=True,
        display_order=0,
    )
    org_plan = PricingPlan(
        id=uuid.uuid4(),
        name="Org Pack",
        credits=5000,
        price_usd=49.00,
        category="org",
        is_active=True,
        display_order=1,
    )
    mock_result = MagicMock()
    mock_result.scalars().all.return_value = [user_plan, org_plan]
    mock_db.execute.return_value = mock_result

    all_plans = await get_active_public_pricing_plans(mock_db)
    assert len(all_plans) == 2
    assert all_plans[0].category == PricingPlanCategory.USERS
    assert all_plans[1].category == PricingPlanCategory.ORG


@pytest.mark.asyncio
async def test_seed_default_pricing_plans():
    mock_db = AsyncMock()
    mock_result = MagicMock()
    # When table is empty
    mock_result.scalars().all.return_value = []
    mock_db.execute.return_value = mock_result

    await seed_default_pricing_plans_if_empty(mock_db)

    # 6 plans added
    assert mock_db.add.call_count == 6
    added_plans = [call.args[0] for call in mock_db.add.call_args_list]
    
    assert added_plans[0].name == "Starter Pack"
    assert added_plans[0].credits == 210
    assert added_plans[0].price_usd == 3.50

    assert added_plans[5].name == "Master Pack"
    assert added_plans[5].credits == 2240
    assert added_plans[5].price_usd == 28.00


@pytest.mark.asyncio
async def test_calculate_pricing_endpoint():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # 1. Request with credits = 60
        res = await ac.post("/api/v1/pricing/calculate", json={"credits": 60})
        assert res.status_code == 200
        data = res.json()
        assert data["credits"] == 60
        assert data["price_usd"] == 1.00
        assert "~1 Hour" in data["session_time"]
        assert "~360 MCQ" in data["mcq_questions"]

        # 2. Request with mcq_count = 8 (ceiling rounds 1.333 to 2 credits)
        res_mcq = await ac.post("/api/v1/pricing/calculate", json={"mcq_count": 8})
        assert res_mcq.status_code == 200
        data_mcq = res_mcq.json()
        assert data_mcq["mcq_credits_cost"] == 2
        assert data_mcq["credits"] == 2

        # 3. Request with dashboard_minutes = 1.4 (ceiling rounds to 2 credits)
        res_dash = await ac.post("/api/v1/pricing/calculate", json={"dashboard_minutes": 1.4})
        assert res_dash.status_code == 200
        data_dash = res_dash.json()
        assert data_dash["dashboard_credits_cost"] == 2
        assert data_dash["credits"] == 2


@pytest.mark.asyncio
async def test_calculate_quiz_and_session_costs():
    from app.shared.services.pricing_service import (
        calculate_quiz_credits,
        calculate_session_credits,
    )

    # Unit calculations
    # 1. 10 questions base = 2 credits
    assert calculate_quiz_credits(10, has_session=False, has_document=False) == 2
    # 2. 10 questions + session = 2 + 5 = 7 credits
    assert calculate_quiz_credits(10, has_session=True, has_document=False) == 7
    # 3. 10 questions + document = 2 + 5 = 7 credits
    assert calculate_quiz_credits(10, has_session=False, has_document=True) == 7
    # 4. 10 questions + session + document = 2 + 5 + 5 = 12 credits
    assert calculate_quiz_credits(10, has_session=True, has_document=True) == 12

    # Sessions: 1 credit per minute, no extra surcharge
    assert calculate_session_credits(15) == 15
    assert calculate_session_credits(30) == 30
    assert calculate_session_credits(60) == 60

    # API endpoints
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        # Quiz cost endpoint
        res_quiz = await ac.post("/api/v1/pricing/calculate-quiz", json={
            "question_count": 10,
            "has_session": True,
            "has_document": True,
        })
        assert res_quiz.status_code == 200
        q_data = res_quiz.json()
        assert q_data["question_count"] == 10
        assert q_data["base_credits"] == 2
        assert q_data["session_extra_credits"] == 5
        assert q_data["document_extra_credits"] == 5
        assert q_data["total_credits"] == 12

        # Session cost endpoint
        res_sess = await ac.post("/api/v1/pricing/calculate-session", json={"duration_minutes": 25})
        assert res_sess.status_code == 200
        s_data = res_sess.json()
        assert s_data["duration_minutes"] == 25
        assert s_data["total_credits"] == 25


@pytest.mark.asyncio
async def test_quiz_and_session_credit_deduction_and_insufficient_balance():
    from app.models.user import User
    from app.models.project import Project
    from app.agents.quiz_agent.services.quiz_crud_service import QuizCrudService
    from app.schemas.quiz_schema import CreateQuizRequest
    from app.common.enums import QuizDifficulty, OrgUserRole
    from fastapi import BackgroundTasks, HTTPException
    from app.db.connection import SessionLocal

    async with SessionLocal() as db:
        user_id = uuid.uuid4()
        # User starts with only 5 credits
        test_user = User(
            id=user_id,
            email=f"credit_tester_{user_id.hex[:8]}@example.com",
            full_name="Credit Tester",
            role=OrgUserRole.STUDENT,
            credits=5,
        )
        project_id = uuid.uuid4()
        test_project = Project(id=project_id, user_id=user_id, name="Test Pricing Proj")
        db.add_all([test_user, test_project])
        await db.commit()

        bg = BackgroundTasks()

        # 1. Attempt creating quiz requiring 12 credits (10 MCQs + session + document = 2 + 5 + 5 = 12 credits)
        # Expected: 402 Payment Required
        sess_mock_id = uuid.uuid4()
        doc_mock_id = uuid.uuid4()
        expensive_quiz_payload = CreateQuizRequest(
            name="Expensive Quiz",
            prompt="Machine Learning",
            max_questions=10,
            difficulty=QuizDifficulty.MEDIUM,
            session_id=sess_mock_id,
            document_ids=[doc_mock_id],
        )

        with pytest.raises(HTTPException) as exc_info:
            await QuizCrudService.create_quiz(
                db=db,
                project_id=project_id,
                user_id=user_id,
                payload=expensive_quiz_payload,
                background_tasks=bg,
            )
        # Either session validation or credits validation fires (credits is step 4.5)
        # If session_id doesn't exist, verify_session_access checks ownership first.
        # So let's test with no fake session/doc, but max_questions=50 (base = ceil(50*25/150) = 9 credits > 5 credits)
        quiz_payload_50 = CreateQuizRequest(
            name="50 Questions Quiz",
            prompt="Machine Learning",
            max_questions=50,
            difficulty=QuizDifficulty.MEDIUM,
        )
        with pytest.raises(HTTPException) as exc_info_credit:
            await QuizCrudService.create_quiz(
                db=db,
                project_id=project_id,
                user_id=user_id,
                payload=quiz_payload_50,
                background_tasks=bg,
            )
        assert exc_info_credit.value.status_code == 402
        assert "Insufficient credits" in exc_info_credit.value.detail

        # 2. Give user 20 credits, now create 10-question quiz (costs 2 credits)
        test_user.credits = 20
        await db.commit()

        quiz_payload_10 = CreateQuizRequest(
            name="10 Questions Quiz",
            prompt="Machine Learning",
            max_questions=10,
            difficulty=QuizDifficulty.MEDIUM,
        )
        summary = await QuizCrudService.create_quiz(
            db=db,
            project_id=project_id,
            user_id=user_id,
            payload=quiz_payload_10,
            background_tasks=bg,
        )
        assert summary.title == "10 Questions Quiz"

        # Check that exactly 2 credits were deducted: 20 - 2 = 18
        await db.refresh(test_user)
        assert test_user.credits == 18

        # Cleanup
        from sqlalchemy import delete
        from app.models.quiz import ProjectQuiz
        await db.execute(delete(ProjectQuiz).where(ProjectQuiz.user_id == user_id))
        await db.execute(delete(Project).where(Project.id == project_id))
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()




