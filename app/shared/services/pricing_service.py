import uuid
import logging
import math
from datetime import datetime, timezone, timedelta
from typing import List, Optional, TypedDict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import text
from fastapi import HTTPException, status
from app.models.pricing_plan import PricingPlan
from app.common.enums import PricingPlanCategory
from app.schemas.pricing_schema import (
    PricingPlanCreate,
    PricingPlanUpdate,
    PricingPlanPublicResponse,
    AdminPricingPlanResponse,
    CheckoutPriceValidationResponse,
)

logger = logging.getLogger(__name__)

CREDITS_PER_USD: int = 48
SESSION_MINUTES_TARGET: int = 170
CREDITS_FOR_SESSION_TARGET: int = 170
MCQ_TARGET: int = 680
CREDITS_FOR_MCQ_TARGET: int = 170

def calculate_estimates(credits: int) -> tuple[str, str]:
    """
    Computes human-friendly estimates for session time and MCQ questions based on credit count.
    Model: Qwen 3.8 Flash.
    1 credit = 1 minute of live session.
    170 credits = ~2 Hours 50 Mins (~2.83 hours) of live session.
    170 credits = ~680 MCQ questions (4 MCQs per credit).
    """
    if not credits or credits <= 0:
        return "~0 Mins Live Session", "~0 MCQ Questions"

    total_minutes = credits
    hours = total_minutes // 60
    mins = total_minutes % 60

    if hours == 0:
        session_time = f"~{mins} Mins Live Session"
    elif mins == 0:
        session_time = f"~{hours} {'Hour' if hours == 1 else 'Hours'} Live Session"
    else:
        session_time = f"~{hours} {'Hour' if hours == 1 else 'Hours'} {mins} Mins Live Session"

    total_mcqs = credits * 4
    mcq_questions = f"~{total_mcqs:,} MCQ Questions"

    return session_time, mcq_questions

def get_volume_discount_percent(credits: int) -> int:
    """
    Computes a gentle volume discount percentage that decreases price slightly
    as credit amounts increase.
    """
    if credits < 200:
        return 0
    elif credits < 300:
        return 2
    elif credits < 500:
        return 3
    elif credits < 750:
        return 5
    elif credits < 1000:
        return 7
    elif credits < 2000:
        return 8
    elif credits < 3000:
        return 10
    elif credits < 5000:
        return 12
    elif credits < 10000:
        return 15
    return 18

def calculate_dynamic_price(credits: int) -> float:
    """
    Calculates dynamic price with subtle volume discount based on credit count.
    Base rate: 48 credits = $1.00 ($1.00 / 48 per credit).
    """
    if not credits or credits <= 0:
        return 0.0
    discount_pct = get_volume_discount_percent(credits)
    base_price = credits / float(CREDITS_PER_USD)
    discounted = base_price * (1.0 - (discount_pct / 100.0))
    return round(discounted, 2)

MCQ_SESSION_GROUNDING_CREDITS: int = 5
MCQ_DOCUMENT_GROUNDING_CREDITS: int = 5

def calculate_mcq_credits(question_count: int) -> int:
    """
    Calculates the base credits required for a given number of MCQ questions.
    Calibrated for Qwen 3.8 Flash: 4 questions per credit (ceil, no decimals).
    """
    if not question_count or question_count <= 0:
        return 0
    return math.ceil(question_count / 4.0)

def calculate_quiz_credits(
    question_count: int,
    has_session: bool = False,
    has_document: bool = False,
) -> int:
    """
    Calculates total credits for generating an MCQ quiz:
    - Base: Calibrated for Qwen 3.8 Flash (4 questions per credit).
    - Session context attached: +5 credits.
    - PDF/document context attached: +5 credits.
    - Both attached: +10 credits.
    """
    base = calculate_mcq_credits(question_count)
    extra = 0
    if has_session:
        extra += MCQ_SESSION_GROUNDING_CREDITS
    if has_document:
        extra += MCQ_DOCUMENT_GROUNDING_CREDITS
    return base + extra

def calculate_dashboard_credits(minutes: float) -> int:
    """
    Calculates the credits required for live dashboard session minutes.
    Calibrated for Qwen 3.8 Flash: 1 credit per minute.
    Rounds up to max credits (ceiling, no decimals).
    """
    if not minutes or minutes <= 0:
        return 0
    return math.ceil(minutes)

def calculate_session_credits(duration_minutes: int) -> int:
    """
    Calculates credits for live tutoring session:
    Calibrated for Qwen 3.8 Flash: 1 credit per minute.
    No extra surcharge for sessions (just MCQs).
    """
    return calculate_dashboard_credits(float(duration_minutes))

def calculate_credits_for_usd(amount_usd: float) -> int:
    """
    Calculates base credits for a given USD price (48 credits per $1.00).
    Rounds up to whole credits.
    """
    if not amount_usd or amount_usd <= 0:
        return 0
    return math.ceil(amount_usd * CREDITS_PER_USD)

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
    Evaluates promotional sale validity with a built-in grace period (default 5 minutes).
    Rule B: Honors checkout within grace window if the promotional price expired while user was in checkout.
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
        grace_end = end_tz + timedelta(minutes=grace_minutes)
        if now > grace_end:
            return False
            
    return True

def calculate_remaining_hours(plan: PricingPlan) -> Optional[float]:
    """
    Computes remaining sale hours if an end date is configured.
    """
    if not is_sale_valid(plan) or not plan.sale_end_date:
        return None
        
    now = datetime.now(timezone.utc)
    end_tz = plan.sale_end_date if plan.sale_end_date.tzinfo else plan.sale_end_date.replace(tzinfo=timezone.utc)
    diff_seconds = (end_tz - now).total_seconds()
    if diff_seconds <= 0:
        return 0.0
    return round(diff_seconds / 3600.0, 1)

async def get_active_public_pricing_plans(
    db: AsyncSession,
    category: Optional[PricingPlanCategory] = None
) -> List[PricingPlanPublicResponse]:
    """
    Retrieves all active pricing plans formatted for the public landing page, optionally filtered by category.
    """
    query = select(PricingPlan).filter(PricingPlan.is_active == True)
    if category is not None:
        cat_val = category.value if hasattr(category, "value") else str(category)
        query = query.filter(PricingPlan.category == cat_val)
        
    query = query.order_by(PricingPlan.price_usd.asc(), PricingPlan.credits.asc())
    result = await db.execute(query)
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
            
        cat_enum = PricingPlanCategory.ORG if p.category == PricingPlanCategory.ORG.value else PricingPlanCategory.USERS
            
        public_responses.append(
            PricingPlanPublicResponse(
                id=p.id,
                name=p.name,
                credits=p.credits,
                price=format_price(p.price_usd),
                price_usd=p.price_usd,
                category=cat_enum,
                is_sale_active=sale_valid,
                sale_price=effective_sale_price,
                sale_price_usd=effective_sale_price_usd,
                sale_discount_percent=discount_percent if sale_valid else None,
                sale_end_date=p.sale_end_date if sale_valid else None,
                remaining_hours=remaining_hours,
                badge_text=badge if sale_valid else p.badge_text,
                session_time=default_session_time,
                mcq_questions=default_mcq,
                display_order=p.display_order,
            )
        )
        
    return public_responses

async def get_all_admin_pricing_plans(
    db: AsyncSession,
    category: Optional[PricingPlanCategory] = None
) -> List[AdminPricingPlanResponse]:
    """
    Retrieves all pricing plans for the admin portal with computed remaining hours, optionally filtered by category.
    """
    query = select(PricingPlan)
    if category is not None:
        cat_val = category.value if hasattr(category, "value") else str(category)
        query = query.filter(PricingPlan.category == cat_val)
        
    query = query.order_by(PricingPlan.price_usd.asc(), PricingPlan.credits.asc())
    result = await db.execute(query)
    plans = result.scalars().all()
    
    admin_responses: List[AdminPricingPlanResponse] = []
    for p in plans:
        sale_valid = is_sale_valid(p)
        remaining_hours = calculate_remaining_hours(p)
        cat_enum = PricingPlanCategory.ORG if p.category == PricingPlanCategory.ORG.value else PricingPlanCategory.USERS
        admin_responses.append(
            AdminPricingPlanResponse(
                id=p.id,
                name=p.name,
                credits=p.credits,
                price_usd=p.price_usd,
                category=cat_enum,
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
            
    cat_val = data.category.value if hasattr(data.category, "value") else str(data.category or "users")
    plan_name = data.name.strip() if data.name and data.name.strip() else f"{data.credits:,} Credits"
    disp_order = data.display_order if (data.display_order is not None and data.display_order > 0) else int(round(data.price_usd * 100))

    plan = PricingPlan(
        id=uuid.uuid4(),
        name=plan_name,
        credits=data.credits,
        price_usd=data.price_usd,
        category=cat_val,
        is_sale_active=data.is_sale_active,
        sale_price_usd=sale_price,
        sale_discount_percent=discount_pct,
        sale_start_date=start_date,
        sale_end_date=end_date,
        badge_text=badge,
        session_time_estimate=data.session_time_estimate or default_session_time,
        mcq_estimate=data.mcq_estimate or default_mcq,
        display_order=disp_order,
        is_active=data.is_active,
    )
    db.add(plan)
    await db.commit()
    await db.refresh(plan)
    logger.info(f"[Pricing] Created new plan {plan.id} '{plan.name}' [{cat_val}] ({plan.credits} credits, ${plan.price_usd})")
    return plan

async def update_pricing_plan(db: AsyncSession, plan_id: uuid.UUID, data: PricingPlanUpdate) -> Optional[PricingPlan]:
    """
    Updates an existing pricing plan with automated sale duration, category, and discount calculations.
    """
    result = await db.execute(select(PricingPlan).filter(PricingPlan.id == plan_id))
    plan = result.scalars().first()
    if not plan:
        return None
        
    update_dict = data.model_dump(exclude_unset=True)

    if "category" in update_dict and update_dict["category"] is not None:
        cat_obj = update_dict["category"]
        update_dict["category"] = cat_obj.value if hasattr(cat_obj, "value") else str(cat_obj)
    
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


class SeededPlanData(TypedDict):
    name: str
    credits: int
    price_usd: float
    category: str
    badge_text: Optional[str]
    display_order: int


DEFAULT_SEEDED_PLANS: list[SeededPlanData] = [
    {
        "name": "Starter Pack",
        "credits": 170,
        "price_usd": 3.50,
        "category": PricingPlanCategory.USERS.value,
        "badge_text": None,
        "display_order": 100,
    },
    {
        "name": "Basic Pack",
        "credits": 310,
        "price_usd": 6.00,
        "category": PricingPlanCategory.USERS.value,
        "badge_text": "+22 BONUS",
        "display_order": 200,
    },
    {
        "name": "Student Pack",
        "credits": 540,
        "price_usd": 10.00,
        "category": PricingPlanCategory.USERS.value,
        "badge_text": "POPULAR",
        "display_order": 300,
    },
    {
        "name": "Scholar Pack",
        "credits": 850,
        "price_usd": 15.00,
        "category": PricingPlanCategory.USERS.value,
        "badge_text": "+130 BONUS",
        "display_order": 400,
    },
    {
        "name": "Pro Pack",
        "credits": 1200,
        "price_usd": 20.00,
        "category": PricingPlanCategory.USERS.value,
        "badge_text": "GREAT VALUE",
        "display_order": 500,
    },
    {
        "name": "Master Pack",
        "credits": 1750,
        "price_usd": 28.00,
        "category": PricingPlanCategory.USERS.value,
        "badge_text": "BEST VALUE",
        "display_order": 600,
    },
]

async def seed_default_pricing_plans_if_empty(db: AsyncSession) -> None:
    """
    Ensures the category column is migrated, seeds default pricing plans if empty,
    or synchronizes default seeded plans with updated credit calibrations.
    """
    # Safe auto-migration for existing SQLite/PostgreSQL instances
    try:
        await db.execute(text("ALTER TABLE pricing_plans ADD COLUMN IF NOT EXISTS category VARCHAR DEFAULT 'users' NOT NULL;"))
        await db.commit()
    except Exception as e:
        logger.debug(f"[Pricing] Migration column check: {e}")
        await db.rollback()

    try:
        count_res = await db.execute(select(PricingPlan))
        existing_plans = count_res.scalars().all()
        existing_by_name = {p.name: p for p in existing_plans}

        if len(existing_plans) == 0:
            logger.info("[Pricing] Seeding 6 default pricing plans...")
            for plan_data in DEFAULT_SEEDED_PLANS:
                s_time, mcq = calculate_estimates(int(plan_data["credits"]))
                plan = PricingPlan(
                    id=uuid.uuid4(),
                    name=plan_data["name"],
                    credits=plan_data["credits"],
                    price_usd=plan_data["price_usd"],
                    category=plan_data["category"],
                    badge_text=plan_data["badge_text"],
                    session_time_estimate=s_time,
                    mcq_estimate=mcq,
                    display_order=plan_data["display_order"],
                    is_active=True,
                    is_sale_active=False,
                )
                db.add(plan)
            await db.commit()
            logger.info(f"[Pricing] Successfully seeded {len(DEFAULT_SEEDED_PLANS)} default pricing plans.")
        else:
            # Synchronize known seeded plans if their calibrated credits need updating
            updated_any = False
            for plan_data in DEFAULT_SEEDED_PLANS:
                plan_obj = existing_by_name.get(plan_data["name"])
                if plan_obj and plan_obj.credits != plan_data["credits"]:
                    s_time, mcq = calculate_estimates(int(plan_data["credits"]))
                    plan_obj.credits = plan_data["credits"]
                    plan_obj.price_usd = plan_data["price_usd"]
                    plan_obj.badge_text = plan_data["badge_text"]
                    plan_obj.session_time_estimate = s_time
                    plan_obj.mcq_estimate = mcq
                    updated_any = True
            if updated_any:
                await db.commit()
                logger.info("[Pricing] Successfully synchronized default pricing plans to updated credits.")
    except Exception as e:
        logger.error(f"[Pricing] Failed to seed default pricing plans: {e}")
        await db.rollback()


