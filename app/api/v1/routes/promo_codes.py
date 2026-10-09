from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.models.user import User
from app.security.dependencies import get_current_user
from app.schemas.promo_code_schema import PromoCodeRedeemRequest, PromoCodeRedeemResponse
from app.shared.services import promo_code_service
from app.core.rate_limiter import limiter

router = APIRouter()


@router.post("/redeem", response_model=PromoCodeRedeemResponse)
@limiter.limit("10/minute")
async def redeem_promo_code(
    request: Request,
    data: PromoCodeRedeemRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Redeem a promo code for credits. Each user can redeem a given code once."""
    return await promo_code_service.redeem_promo_code(db, current_user, data.code)
