import uuid
from typing import List
from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.models.promo_code import PROMO_CODE_MAX_LENGTH, PROMO_CODE_MAX_CREDITS
from app.schemas.promo_code_schema import (
    PromoCodeCreate,
    PromoCodeUpdate,
    PromoCodeAdminResponse,
    PromoCodeLimitsResponse,
)
from app.shared.services import promo_code_service
from app.core.rate_limiter import limiter

router = APIRouter()


@router.get("/limits", response_model=PromoCodeLimitsResponse)
async def get_promo_code_limits(admin_user: User = Depends(get_current_admin_user)):
    return PromoCodeLimitsResponse(max_code_length=PROMO_CODE_MAX_LENGTH, max_credits=PROMO_CODE_MAX_CREDITS)


@router.get("", response_model=List[PromoCodeAdminResponse])
@limiter.limit("60/minute")
async def list_promo_codes(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user),
):
    return await promo_code_service.list_promo_codes(db)


@router.post("", response_model=PromoCodeAdminResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_promo_code(
    request: Request,
    data: PromoCodeCreate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user),
):
    return await promo_code_service.create_promo_code(db, data)


@router.put("/{promo_id}", response_model=PromoCodeAdminResponse)
@limiter.limit("30/minute")
async def update_promo_code(
    promo_id: uuid.UUID,
    request: Request,
    data: PromoCodeUpdate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user),
):
    return await promo_code_service.update_promo_code(db, promo_id, data)


@router.delete("/{promo_id}")
@limiter.limit("30/minute")
async def delete_promo_code(
    promo_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user),
):
    await promo_code_service.delete_promo_code(db, promo_id)
    return {"message": "Promo code deleted"}
