import uuid
import logging
from datetime import datetime, timezone, timedelta
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException, status
from app.models.pricing_plan import PricingPlan
from app.schemas.pricing_schema import (
    PricingPlanCreate,
    PricingPlanUpdate,
    PricingPlanPublicResponse,
    AdminPricingPlanResponse,
    CheckoutPriceValidationResponse,
)

logger = logging.getLogger(__name__)

def calculate_estimates(credits: int) -> tuple[str, str]:
    """
    Computes human-friendly estimates for session time and MCQ questions based on credit count.
    1 credit = 1 minute of live classroom time OR 9 MCQ questions.
    """
    total_minutes = credits
    hours = total_minutes // 60
    mins = total_minutes % 60
    
    if hours == 0:
        session_time = f"~{mins} Mins Live Session"
    elif mins == 0:
        session_time = f"~{hours} {'Hour' if hours == 1 else 'Hours'} Live Session"
    else:
        session_time = f"~{hours} {'Hour' if hours == 1 else 'Hours'} {mins} Mins Live Session"
        
    total_mcqs = credits * 9
    mcq_questions = f"~{total_mcqs:,} MCQ Questions"
    
    return session_time, mcq_questions

def format_price(amount_usd: float) -> str:
    """Formats float price to clean string (e.g., $1.50, $12, $3.50)."""
    if amount_usd.is_integer():
        return f"${int(amount_usd)}"
    return f"${amount_usd:.2f}"

def is_sale_valid(plan: PricingPlan) -> bool:
    """
    Checks if a plan's sale is currently active based on boolean flag and optional date duration bounds.
    """
    if not plan.is_sale_active:
        return False
    
    now = datetime.now(timezone.utc)
    if plan.sale_start_date:
        start_tz = plan.sale_start_date if plan.sale_start_date.tzinfo else plan.sale_start_date.replace(tzinfo=timezone.utc)
        if now < start_tz:
            return False
            
    if plan.sale_end_date:
        end_tz = plan.sale_end_date if plan.sale_end_date.tzinfo else plan.sale_end_date.replace(tzinfo=timezone.utc)
        if now > end_tz:
            return False
            
    return True

def is_sale_valid_with_grace(plan: PricingPlan, grace_minutes: int = 5) -> bool:
    """
    Checks if a plan's sale is active, with a grace period (default 5 minutes)
    for in-flight checkout requests to protect users near the cutoff boundary.
    """
    if not plan.is_sale_active:
        return False
    
    now = datetime.now(timezone.utc)
    if plan.sale_start_date:
        start_tz = plan.sale_start_date if plan.sale_start_date.tzinfo else plan.sale_start_date.replace(tzinfo=timezone.utc)
        if now < start_tz:
            return False
            
    if plan.sale_end_date:
        end_tz = plan.sale_end_date if plan.sale_end_date.tzinfo else plan.sale_end_date.replace(tzinfo=timezone.utc)
        if now > (end_tz + timedelta(minutes=grace_minutes)):
            return False
            
    return True

def calculate_remaining_hours(plan: PricingPlan) -> Optional[float]:
    """
    Computes remaining sale hours if sale is active and has an end date.
    """
    if not is_sale_valid(plan) or not plan.sale_end_date:
        return None
        
    now = datetime.now(timezone.utc)
    end_tz = plan.sale_end_date if plan.sale_end_date.tzinfo else plan.sale_end_date.replace(tzinfo=timezone.utc)
    diff_seconds = (end_tz - now).total_seconds()
    if diff_seconds <= 0:
        return 0.0
    return round(diff_seconds / 3600.0, 1)

async def get_active_public_pricing_plans(db: AsyncSession) -> List[PricingPlanPublicResponse]:
    """
    Retrieves all active pricing plans formatted for the public landing page.
    """
    result = await db.execute(
        select(PricingPlan)
        .filter(PricingPlan.is_active == True)
        .order_by(PricingPlan.display_order.asc(), PricingPlan.credits.asc())
    )
    plans = result.scalars().all()
    
    public_responses: List[PricingPlanPublicResponse] = []
    for p in plans:
        sale_valid = is_sale_valid(p)
        remaining_hours = calculate_remaining_hours(p)
        default_session_time, default_mcq = calculate_estimates(p.credits)
        
        effective_sale_price_usd = p.sale_price_usd if (sale_valid and p.sale_price_usd is not None) else None
        effective_sale_price = format_price(effective_sale_price_usd) if effective_sale_price_usd is not None else None
        
        # Calculate discount percentage if not explicitly provided
        discount_percent = p.sale_discount_percent
        if sale_valid and effective_sale_price_usd is not None and discount_percent is None and p.price_usd > 0:
            discount_percent = int(round((1 - (effective_sale_price_usd / p.price_usd)) * 100))
            
        badge = p.badge_text
        if sale_valid and not badge and discount_percent:
            badge = f"{discount_percent}% OFF"
            
        public_responses.append(
            PricingPlanPublicResponse(
                id=p.id,
                name=p.name,
                credits=p.credits,
                price=format_price(p.price_usd),
                price_usd=p.price_usd,
                is_sale_active=sale_valid,
                sale_price=effective_sale_price,
                sale_price_usd=effective_sale_price_usd,
                sale_discount_percent=discount_percent if sale_valid else None,
                sale_end_date=p.sale_end_date if sale_valid else None,
                remaining_hours=remaining_hours,
                badge_text=badge if sale_valid else p.badge_text,
                session_time=p.session_time_estimate or default_session_time,
                mcq_questions=p.mcq_estimate or default_mcq,
                display_order=p.display_order,
            )
        )
        
    return public_responses

async def get_all_admin_pricing_plans(db: AsyncSession) -> List[AdminPricingPlanResponse]:
    """
    Retrieves all pricing plans for the admin portal with computed remaining hours.
    """
    result = await db.execute(
        select(PricingPlan).order_by(PricingPlan.display_order.asc(), PricingPlan.credits.asc())
    )
    plans = result.scalars().all()
    
    admin_responses: List[AdminPricingPlanResponse] = []
    for p in plans:
        sale_valid = is_sale_valid(p)
        remaining_hours = calculate_remaining_hours(p)
        admin_responses.append(
            AdminPricingPlanResponse(
                id=p.id,
                name=p.name,
                credits=p.credits,
                price_usd=p.price_usd,
                is_sale_active=p.is_sale_active,
                sale_price_usd=p.sale_price_usd,
                sale_discount_percent=p.sale_discount_percent,
                sale_start_date=p.sale_start_date,
                sale_end_date=p.sale_end_date,
                remaining_hours=remaining_hours,
                badge_text=p.badge_text,
                session_time_estimate=p.session_time_estimate,
                mcq_estimate=p.mcq_estimate,
                display_order=p.display_order,
                is_active=p.is_active,
            )
        )
    return admin_responses

async def create_pricing_plan(db: AsyncSession, data: PricingPlanCreate) -> PricingPlan:
    """
    Creates a new pricing plan in the database with automated sale duration and discount calculations.
    """
    default_session_time, default_mcq = calculate_estimates(data.credits)
    
    sale_price = data.sale_price_usd
    discount_pct = data.sale_discount_percent
    start_date = data.sale_start_date
    end_date = data.sale_end_date
    
    if data.is_sale_active:
        if data.sale_duration_hours and data.sale_duration_hours > 0:
            now_utc = datetime.now(timezone.utc)
            start_date = now_utc
            end_date = now_utc + timedelta(hours=data.sale_duration_hours)
            
        if sale_price is not None and data.price_usd > 0:
            discount_pct = int(round((1 - (sale_price / data.price_usd)) * 100))
        elif discount_pct is not None and data.price_usd > 0:
            sale_price = round(data.price_usd * (1 - (discount_pct / 100)), 2)
            
    badge = data.badge_text
    if data.is_sale_active and not badge and discount_pct:
        badge = f"{discount_pct}% OFF"
            
    plan = PricingPlan(
        id=uuid.uuid4(),
        name=data.name,
        credits=data.credits,
        price_usd=data.price_usd,
        is_sale_active=data.is_sale_active,
        sale_price_usd=sale_price,
        sale_discount_percent=discount_pct,
        sale_start_date=start_date,
        sale_end_date=end_date,
        badge_text=badge,
        session_time_estimate=data.session_time_estimate or default_session_time,
        mcq_estimate=data.mcq_estimate or default_mcq,
        display_order=data.display_order,
        is_active=data.is_active,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    logger.info(f"[Pricing] Created new plan {plan.id} '{plan.name}' ({plan.credits} credits, ${plan.price_usd})")
    return plan

async def update_pricing_plan(db: AsyncSession, plan_id: uuid.UUID, data: PricingPlanUpdate) -> Optional[PricingPlan]:
    """
    Updates an existing pricing plan with automated sale duration and discount calculations.
    """
    result = await db.execute(select(PricingPlan).filter(PricingPlan.id == plan_id))
    plan = result.scalars().first()
    if not plan:
        return None
        
    update_dict = data.model_dump(exclude_unset=True)
    
    # Auto recompute estimates if credits changed
    if "credits" in update_dict and update_dict["credits"] is not None:
        new_credits = update_dict["credits"]
        if "session_time_estimate" not in update_dict:
            def_time, def_mcq = calculate_estimates(new_credits)
            plan.session_time_estimate = def_time
            plan.mcq_estimate = def_mcq
            
    # Handle duration hours
    if "sale_duration_hours" in update_dict:
        duration_hours = update_dict.pop("sale_duration_hours")
        if duration_hours and duration_hours > 0:
            now_utc = datetime.now(timezone.utc)
            update_dict["sale_start_date"] = now_utc
            update_dict["sale_end_date"] = now_utc + timedelta(hours=duration_hours)
            
    price = update_dict.get("price_usd", plan.price_usd)
    is_sale = update_dict.get("is_sale_active", plan.is_sale_active)
    
    if is_sale:
        if "sale_price_usd" in update_dict and update_dict["sale_price_usd"] is not None and price > 0:
            sp = update_dict["sale_price_usd"]
            discount_pct = int(round((1 - (sp / price)) * 100))
            update_dict["sale_discount_percent"] = discount_pct
            if not update_dict.get("badge_text") and not plan.badge_text:
                update_dict["badge_text"] = f"{discount_pct}% OFF"
        elif "sale_discount_percent" in update_dict and update_dict["sale_discount_percent"] is not None and "sale_price_usd" not in update_dict:
            pct = update_dict["sale_discount_percent"]
            update_dict["sale_price_usd"] = round(price * (1 - (pct / 100)), 2)
            
    for k, v in update_dict.items():
        setattr(plan, k, v)
        
    await db.commit()
    await db.refresh(plan)
    logger.info(f"[Pricing] Updated plan {plan.id} '{plan.name}'")
    return plan

async def delete_pricing_plan(db: AsyncSession, plan_id: uuid.UUID) -> bool:
    """
    Deletes a pricing plan by ID.
    """
    result = await db.execute(select(PricingPlan).filter(PricingPlan.id == plan_id))
    plan = result.scalars().first()
    if not plan:
        return False
        
    await db.delete(plan)
    await db.commit()
    logger.info(f"[Pricing] Deleted plan {plan_id}")
    return True

async def validate_checkout_pricing(
    db: AsyncSession,
    plan_id: uuid.UUID,
    expected_price_usd: float,
    grace_minutes: int = 5,
) -> CheckoutPriceValidationResponse:
    """
    Guarantees Zero Silent Overcharging (Rule B):
    If a student attempts to checkout with an expected promotional price that has expired
    beyond the grace window, rejects the checkout with HTTP 409 Conflict, informing the student
    of the updated price before they can be charged.
    """
    result = await db.execute(select(PricingPlan).filter(PricingPlan.id == plan_id))
    plan = result.scalars().first()
    if not plan or not plan.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The requested pricing plan is no longer available."
        )
        
    sale_honored = is_sale_valid_with_grace(plan, grace_minutes=grace_minutes)
    current_price = plan.sale_price_usd if (sale_honored and plan.sale_price_usd is not None) else plan.price_usd
    current_price_formatted = format_price(current_price)
    
    # Check if user expected a cheaper/sale price that is no longer honored
    if round(expected_price_usd, 2) < round(current_price, 2):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This promotional sale has just ended. The updated price is {current_price_formatted}. Please confirm before completing your purchase."
        )
        
    return CheckoutPriceValidationResponse(
        is_valid=True,
        is_price_changed=False,
        plan_id=plan.id,
        plan_name=plan.name,
        credits=plan.credits,
        charged_price_usd=current_price,
        charged_price_formatted=current_price_formatted,
        message="Price verified successfully."
    )

async def seed_default_pricing_plans_if_empty(db: AsyncSession) -> None:
    """
    Seeds initial default 4 packs if the pricing_plans table is empty.
    """
    result = await db.execute(select(PricingPlan).limit(1))
    existing = result.scalars().first()
    if existing:
        return
        
    default_packs = [
        PricingPlan(
            id=uuid.uuid4(),
            name="Starter Pack",
            credits=100,
            price_usd=1.50,
            session_time_estimate="~1 Hour 40 Mins Live Session",
            mcq_estimate="~900 MCQ Questions",
            display_order=0,
            is_active=True,
        ),
        PricingPlan(
            id=uuid.uuid4(),
            name="Popular Pack",
            credits=300,
            price_usd=3.50,
            session_time_estimate="~5 Hours Live Session",
            mcq_estimate="~2,700 MCQ Questions",
            display_order=1,
            is_active=True,
        ),
        PricingPlan(
            id=uuid.uuid4(),
            name="Pro Pack",
            credits=750,
            price_usd=7.50,
            session_time_estimate="~12.5 Hours Live Session",
            mcq_estimate="~6,750 MCQ Questions",
            display_order=2,
            is_active=True,
        ),
        PricingPlan(
            id=uuid.uuid4(),
            name="Master Pack",
            credits=1250,
            price_usd=12.00,
            session_time_estimate="~20 Hours Live Session",
            mcq_estimate="~11,250 MCQ Questions",
            display_order=3,
            is_active=True,
        ),
    ]
    db.add_all(default_packs)
    await db.commit()
    logger.info("[Pricing] Seeded 4 default pricing plans into database")
