import uuid
from typing import List, Optional
from fastapi import APIRouter, Depends, Request, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.common.enums import PricingPlanCategory
from app.schemas.pricing_schema import (
    PricingPlanCreate,
    PricingPlanUpdate,
    AdminPricingPlanResponse,
)
from app.shared.services.pricing_service import (
    get_all_admin_pricing_plans,
    create_pricing_plan,
    update_pricing_plan,
    delete_pricing_plan,
    seed_default_pricing_plans_if_empty,
)
from app.core.rate_limiter import limiter

router = APIRouter()

@router.get("", response_model=List[AdminPricingPlanResponse])
@limiter.limit("60/minute")
async def list_admin_pricing_plans(
    request: Request,
    category: Optional[PricingPlanCategory] = None,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user)
):
    """
    List all pricing plans for the Admin Portal, optionally filtered by category.
    """
    return await get_all_admin_pricing_plans(db, category=category)

@router.post("", response_model=AdminPricingPlanResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("30/minute")
async def create_admin_pricing_plan(
    request: Request,
    plan_data: PricingPlanCreate,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user)
):
    """
    Create a new pricing plan in the database.
    """
    return await create_pricing_plan(db, plan_data)

@router.put("/{plan_id}", response_model=AdminPricingPlanResponse)
@limiter.limit("30/minute")
async def update_admin_pricing_plan(
    plan_id: uuid.UUID,
    plan_data: PricingPlanUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user)
):
    """
    Update an existing pricing plan.
    """
    updated = await update_pricing_plan(db, plan_id, plan_data)
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pricing plan not found")
    return updated

@router.delete("/{plan_id}")
@limiter.limit("30/minute")
async def delete_admin_pricing_plan(
    plan_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user)
):
    """
    Delete a pricing plan.
    """
    success = await delete_pricing_plan(db, plan_id)
    if not success:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pricing plan not found")
    return {"message": "Pricing plan deleted successfully"}

@router.post("/seed-defaults", status_code=status.HTTP_200_OK)
@limiter.limit("5/minute")
async def seed_defaults(
    request: Request,
    db: AsyncSession = Depends(get_db),
    admin_user: User = Depends(get_current_admin_user)
):
    """
    Seed initial 4 default packs if table is empty.
    """
    await seed_default_pricing_plans_if_empty(db)
    return {"message": "Default pricing packs checked and seeded"}
