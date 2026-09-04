from typing import List, Optional
from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.common.enums import PricingPlanCategory
from app.schemas.pricing_schema import (
    PricingPlanPublicResponse,
    CheckoutPriceValidationRequest,
    CheckoutPriceValidationResponse,
)
from app.shared.services.pricing_service import (
    get_active_public_pricing_plans,
    validate_checkout_pricing,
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
