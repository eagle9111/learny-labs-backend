from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from uuid import UUID
from typing import Optional
from app.common.enums import PricingPlanCategory

class PricingPlanCreate(BaseModel):
    name: Optional[str] = Field(None, max_length=100)
    credits: int = Field(..., gt=0)
    price_usd: float = Field(..., ge=0)
    category: PricingPlanCategory = PricingPlanCategory.USERS
    is_sale_active: bool = False
    sale_price_usd: Optional[float] = Field(None, ge=0)
    sale_duration_hours: Optional[float] = Field(None, gt=0)
    sale_discount_percent: Optional[int] = Field(None, ge=0, le=100)
    sale_start_date: Optional[datetime] = None
    sale_end_date: Optional[datetime] = None
    badge_text: Optional[str] = Field(None, max_length=50)
    session_time_estimate: Optional[str] = Field(None, max_length=100)
    mcq_estimate: Optional[str] = Field(None, max_length=100)
    display_order: int = 0
    is_active: bool = True

class PricingPlanUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    credits: Optional[int] = Field(None, gt=0)
    price_usd: Optional[float] = Field(None, ge=0)
    category: Optional[PricingPlanCategory] = None
    is_sale_active: Optional[bool] = None
    sale_price_usd: Optional[float] = Field(None, ge=0)
    sale_duration_hours: Optional[float] = Field(None, gt=0)
    sale_discount_percent: Optional[int] = Field(None, ge=0, le=100)
    sale_start_date: Optional[datetime] = None
    sale_end_date: Optional[datetime] = None
    badge_text: Optional[str] = Field(None, max_length=50)
    session_time_estimate: Optional[str] = Field(None, max_length=100)
    mcq_estimate: Optional[str] = Field(None, max_length=100)
    display_order: Optional[int] = None
    is_active: Optional[bool] = None

class PricingPlanPublicResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    credits: int
    price: str
    price_usd: float
    category: PricingPlanCategory = PricingPlanCategory.USERS
    is_sale_active: bool
    sale_price: Optional[str] = None
    sale_price_usd: Optional[float] = None
    sale_discount_percent: Optional[int] = None
    sale_end_date: Optional[datetime] = None
    remaining_hours: Optional[float] = None
    badge_text: Optional[str] = None
    session_time: str
    mcq_questions: str
    display_order: int

class AdminPricingPlanResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    credits: int
    price_usd: float
    category: PricingPlanCategory = PricingPlanCategory.USERS
    is_sale_active: bool
    sale_price_usd: Optional[float] = None
    sale_discount_percent: Optional[int] = None
    sale_start_date: Optional[datetime] = None
    sale_end_date: Optional[datetime] = None
    remaining_hours: Optional[float] = None
    badge_text: Optional[str] = None
    session_time_estimate: Optional[str] = None
    mcq_estimate: Optional[str] = None
    display_order: int
    is_active: bool

class CheckoutPriceValidationRequest(BaseModel):
    plan_id: UUID
    expected_price_usd: float = Field(..., ge=0)

class CheckoutPriceValidationResponse(BaseModel):
    is_valid: bool
    is_price_changed: bool
    plan_id: UUID
    plan_name: str
    credits: int
    charged_price_usd: float
    charged_price_formatted: str
    message: Optional[str] = None

class CreditCalculationRequest(BaseModel):
    credits: Optional[int] = Field(None, gt=0, description="Credit amount to calculate price and estimates for")
    mcq_count: Optional[int] = Field(None, ge=0, description="Number of MCQ questions to calculate required credits for")
    dashboard_minutes: Optional[float] = Field(None, ge=0, description="Minutes of live dashboard to calculate required credits for")

class CreditCalculationResponse(BaseModel):
    credits: Optional[int] = None
    price_usd: Optional[float] = None
    price_formatted: Optional[str] = None
    discount_percent: Optional[int] = None
    session_time: Optional[str] = None
    mcq_questions: Optional[str] = None
    mcq_credits_cost: Optional[int] = None
    dashboard_credits_cost: Optional[int] = None


class QuizCostCalculationRequest(BaseModel):
    question_count: int = Field(default=10, ge=1, le=200, description="Number of MCQ questions")
    has_session: bool = Field(default=False, description="Session context attached")
    has_document: bool = Field(default=False, description="Document or PDF attached")


class QuizCostCalculationResponse(BaseModel):
    question_count: int
    base_credits: int
    session_extra_credits: int
    document_extra_credits: int
    total_credits: int
    user_credits: Optional[int] = None
    has_sufficient_credits: Optional[bool] = None


class SessionCostCalculationRequest(BaseModel):
    duration_minutes: int = Field(default=15, ge=15, le=60, description="Session duration in minutes")


class SessionCostCalculationResponse(BaseModel):
    duration_minutes: int
    total_credits: int
    user_credits: Optional[int] = None
    has_sufficient_credits: Optional[bool] = None


