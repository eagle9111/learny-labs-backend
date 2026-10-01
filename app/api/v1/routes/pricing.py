from typing import List, Optional
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.common.enums import PricingPlanCategory
from app.models.user import User
from app.security.dependencies import get_optional_current_user
from app.schemas.pricing_schema import (
    PricingPlanPublicResponse,
    CheckoutPriceValidationRequest,
    CheckoutPriceValidationResponse,
    CreditCalculationRequest,
    CreditCalculationResponse,
    QuizCostCalculationRequest,
    QuizCostCalculationResponse,
    SessionCostCalculationRequest,
    SessionCostCalculationResponse,
)
from app.shared.services.pricing_service import (
    get_active_public_pricing_plans,
    validate_checkout_pricing,
    calculate_estimates,
    calculate_dynamic_price,
    get_volume_discount_percent,
    format_price,
    calculate_mcq_credits,
    calculate_quiz_credits,
    calculate_dashboard_credits,
    calculate_session_credits,
    MCQ_SESSION_GROUNDING_CREDITS,
    MCQ_DOCUMENT_GROUNDING_CREDITS,
)
from app.core.rate_limiter import limiter

router = APIRouter()

@router.get("", response_model=List[PricingPlanPublicResponse])
@limiter.limit("120/minute")
async def get_public_pricing_plans(
    request: Request,
    category: Optional[PricingPlanCategory] = None,
    db: AsyncSession = Depends(get_db)
):
    """
    Public endpoint to fetch active pricing plans for the landing page with dynamically computed sales.
    Optionally filters by category (users or org).
    """
    return await get_active_public_pricing_plans(db, category=category)

@router.post("/validate-checkout", response_model=CheckoutPriceValidationResponse)
@limiter.limit("60/minute")
async def validate_checkout_endpoint(
    request: Request,
    payload: CheckoutPriceValidationRequest,
    db: AsyncSession = Depends(get_db)
):
    """
    Guarantees Zero Silent Overcharging (Rule B):
    Validates that the expected purchase price matches active server pricing or grace window.
    Rejects with 409 Conflict if a sale has expired.
    """
    return await validate_checkout_pricing(
        db=db,
        plan_id=payload.plan_id,
        expected_price_usd=payload.expected_price_usd,
    )

@router.post("/calculate", response_model=CreditCalculationResponse)
@limiter.limit("120/minute")
async def calculate_pricing_endpoint(
    request: Request,
    payload: CreditCalculationRequest,
):
    """
    Dynamic pricing & credit calculation:
    - 60 credits = $1.00 USD
    - 1 credit = 1 minute of live dashboard tutoring (ceiling rounded, no decimals)
    - 25 credits = 150 MCQ questions (ceiling rounded, no decimals)
    """
    credits = payload.credits
    mcq_credits = calculate_mcq_credits(payload.mcq_count) if payload.mcq_count is not None else None
    dashboard_credits = calculate_dashboard_credits(payload.dashboard_minutes) if payload.dashboard_minutes is not None else None

    # If credits wasn't explicitly supplied, but mcq_count or dashboard_minutes was, sum them
    if credits is None and (mcq_credits is not None or dashboard_credits is not None):
        credits = (mcq_credits or 0) + (dashboard_credits or 0)

    price_usd = None
    price_formatted = None
    discount_pct = None
    session_time = None
    mcq_questions = None

    if credits is not None and credits > 0:
        price_usd = calculate_dynamic_price(credits)
        price_formatted = format_price(price_usd)
        discount_pct = get_volume_discount_percent(credits)
        session_time, mcq_questions = calculate_estimates(credits)

    return CreditCalculationResponse(
        credits=credits,
        price_usd=price_usd,
        price_formatted=price_formatted,
        discount_percent=discount_pct,
        session_time=session_time,
        mcq_questions=mcq_questions,
        mcq_credits_cost=mcq_credits,
        dashboard_credits_cost=dashboard_credits,
    )


@router.post("/calculate-quiz", response_model=QuizCostCalculationResponse)
@limiter.limit("120/minute")
async def calculate_quiz_cost_endpoint(
    request: Request,
    payload: QuizCostCalculationRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """
    Calculates the exact credits required for generating an MCQ quiz:
    - Base: 25 credits per 150 questions (keep original price if nothing added)
    - Session context attached: +5 credits
    - PDF/document attached: +5 credits
    - Both attached: +10 credits
    Returns live validation against current user balance if authenticated.
    """
    base_credits = calculate_mcq_credits(payload.question_count)
    session_extra = MCQ_SESSION_GROUNDING_CREDITS if payload.has_session else 0
    doc_extra = MCQ_DOCUMENT_GROUNDING_CREDITS if payload.has_document else 0
    total_credits = base_credits + session_extra + doc_extra

    user_credits = current_user.credits if current_user else None
    has_sufficient = (user_credits >= total_credits) if user_credits is not None else None

    return QuizCostCalculationResponse(
        question_count=payload.question_count,
        base_credits=base_credits,
        session_extra_credits=session_extra,
        document_extra_credits=doc_extra,
        total_credits=total_credits,
        user_credits=user_credits,
        has_sufficient_credits=has_sufficient,
    )


@router.post("/calculate-session", response_model=SessionCostCalculationResponse)
@limiter.limit("120/minute")
async def calculate_session_cost_endpoint(
    request: Request,
    payload: SessionCostCalculationRequest,
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """
    Calculates the exact credits required for a tutoring session:
    - 1 credit per 1 minute of live session
    - Keeps original price with no extra surcharge (just MCQs have extras)
    Returns live validation against current user balance if authenticated.
    """
    total_credits = calculate_session_credits(payload.duration_minutes)
    user_credits = current_user.credits if current_user else None
    has_sufficient = (user_credits >= total_credits) if user_credits is not None else None

    return SessionCostCalculationResponse(
        duration_minutes=payload.duration_minutes,
        total_credits=total_credits,
        user_credits=user_credits,
        has_sufficient_credits=has_sufficient,
    )

