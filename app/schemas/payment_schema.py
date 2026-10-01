import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, ConfigDict, Field, model_validator
from app.common.enums import PaymentStatus, PaymentCurrency, PaymentProvider


class WhishCheckoutRequest(BaseModel):
    plan_id: uuid.UUID = Field(..., description="ID of the pricing plan to purchase")
    currency: PaymentCurrency = Field(default=PaymentCurrency.USD, description="Currency: USD only")
    custom_redirect_url: Optional[str] = Field(None, description="Optional custom post-payment landing redirect URL")
    idempotency_key: Optional[str] = Field(None, max_length=128, description="Optional unique idempotency key to prevent duplicate checkout creations")



class WhishCheckoutResponse(BaseModel):
    transaction_id: uuid.UUID
    external_id: str
    collect_url: str
    checkout_url: Optional[str] = None
    amount: float
    currency: PaymentCurrency
    credits: int
    status: PaymentStatus
    plan_name: str

    @model_validator(mode="after")
    def populate_checkout_url(self) -> "WhishCheckoutResponse":
        if not self.checkout_url and self.collect_url:
            self.checkout_url = self.collect_url
        return self


class UserPaymentTransactionResponse(BaseModel):
    """Safe, user-facing payment transaction response. Excludes internal audit data,
    IP addresses, phone numbers, idempotency keys, and other sensitive fields."""
    id: uuid.UUID
    plan_name: Optional[str] = None
    external_id: str
    provider: str
    amount: float
    currency: str
    status: str
    credits: int
    invoice: Optional[str] = None
    error_message: Optional[str] = None
    settled_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class PaymentTransactionResponse(BaseModel):
    """Full payment transaction response for admin use only.
    Contains sensitive audit, device, and network metadata."""
    id: uuid.UUID
    user_id: uuid.UUID
    user_email: Optional[str] = None
    plan_id: Optional[uuid.UUID] = None
    plan_name: Optional[str] = None
    external_id: str
    provider: str
    amount: float
    currency: str
    status: str
    credits: int
    invoice: Optional[str] = None
    collect_url: Optional[str] = None
    payer_phone_number: Optional[str] = None
    
    # Audit & Device Details
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    callback_count: int = 0
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    refund_reason: Optional[str] = None
    audit_trail: Optional[List[Dict[str, Any]]] = None
    idempotency_key: Optional[str] = None
    settled_at: Optional[datetime] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)



class PaymentReconcileResponse(BaseModel):
    transaction_id: uuid.UUID
    external_id: str
    status: PaymentStatus
    credits: int = 0
    credits_awarded: int = 0
    user_current_credits: int = 0
    payer_phone_number: Optional[str] = None
    message: str
    error_message: Optional[str] = None


class WhishBalanceResponse(BaseModel):
    status: bool
    currency: PaymentCurrency
    balance: float


class PaymentRefundRequest(BaseModel):
    refund_reason: Optional[str] = Field("Customer refund requested", description="Reason for refund")


class PaymentRefundResponse(BaseModel):
    transaction_id: uuid.UUID
    external_id: str
    status: PaymentStatus
    retrieved: bool
    message: str


class PaymentHistoryResponse(BaseModel):
    items: List[UserPaymentTransactionResponse]
    total: int
    page: int
    limit: int
    user_current_credits: int



class UserFundsResponse(BaseModel):
    credits: int
    session_minutes_estimate: str
    mcq_questions_estimate: str
    usd_value_estimate: str
    total_spent_usd: float
    total_purchases_count: int


class TransferRecipientSearchItem(BaseModel):
    id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    pic: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class CreditTransferRequest(BaseModel):
    recipient_id: uuid.UUID = Field(..., description="Target user ID to transfer credits to")
    credits: int = Field(..., ge=25, le=1000000, description="Number of credits to transfer (minimum 25, maximum 1,000,000)")
    note: Optional[str] = Field(None, max_length=200, description="Optional note for the recipient")
    idempotency_key: Optional[str] = Field(None, max_length=128, description="Optional unique idempotency key to prevent duplicate transfers")


class CreditTransferResponse(BaseModel):
    transfer_id: uuid.UUID
    sender_id: uuid.UUID
    recipient_id: uuid.UUID
    recipient_name: Optional[str] = None
    recipient_email: str
    credits_transferred: int
    sender_remaining_credits: int
    note: Optional[str] = None
    idempotency_key: Optional[str] = None
    created_at: datetime


class CreditTransferHistoryItem(BaseModel):
    transfer_id: uuid.UUID
    direction: str  # "sent" or "received"
    other_user_name: Optional[str] = None
    other_user_email: str
    credits: int
    note: Optional[str] = None
    created_at: datetime


# ── Admin Panel Financial & Credit Schemas ──

class AdminPaymentAnalyticsResponse(BaseModel):
    start_date: Optional[datetime] = None
    end_date: Optional[datetime] = None
    total_money_collected_usd: float
    total_transactions_count: int
    successful_transactions_count: int
    failed_transactions_count: int
    refunded_transactions_count: int
    total_refunded_amount_usd: float
    total_credits_purchased: int
    total_credits_transferred: int
    total_credits_remaining_in_app: int
    total_credits_spent_in_app: int


class AdminUserBalanceItem(BaseModel):
    user_id: uuid.UUID
    email: str
    full_name: Optional[str] = None
    role: str
    credits: int
    is_active: bool
    total_spent_usd: float
    total_purchases_count: int

    model_config = ConfigDict(from_attributes=True)


class AdminUserBalancesResponse(BaseModel):
    items: List[AdminUserBalanceItem]
    total: int
    page: int
    limit: int
    total_credits_remaining_in_app: int


class AdminCreditAdjustmentRequest(BaseModel):
    amount: int = Field(..., description="Credits to add (positive) or deduct (negative), cannot be 0")
    reason: str = Field(..., min_length=3, max_length=255, description="Audit reason for credit adjustment")


class AdminCreditAdjustmentResponse(BaseModel):
    user_id: uuid.UUID
    user_email: str
    amount_adjusted: int
    previous_credits: int
    new_credits: int
    reason: str
    adjusted_by: str
    timestamp: datetime


class AdminMoveCreditsRequest(BaseModel):
    from_user_id: uuid.UUID = Field(..., description="Source user ID to deduct credits from")
    to_user_id: uuid.UUID = Field(..., description="Destination user ID to receive credits")
    credits: int = Field(..., ge=1, description="Amount of credits to transfer")
    reason: str = Field(..., min_length=3, max_length=255, description="Audit reason for transfer")


class AdminMoveCreditsResponse(BaseModel):
    transfer_id: uuid.UUID
    from_user_id: uuid.UUID
    from_user_email: str
    from_user_remaining_credits: int
    to_user_id: uuid.UUID
    to_user_email: str
    to_user_new_credits: int
    credits_moved: int
    reason: str
    moved_by: str
    timestamp: datetime


class AdminTransferLogItem(BaseModel):
    id: uuid.UUID
    sender_id: uuid.UUID
    sender_email: str
    sender_name: Optional[str] = None
    recipient_id: uuid.UUID
    recipient_email: str
    recipient_name: Optional[str] = None
    credits: int
    note: Optional[str] = None
    created_at: datetime


class AdminTransferLogsResponse(BaseModel):
    items: List[AdminTransferLogItem]
    total: int
    page: int
    limit: int


class AdminPaymentAuditLogItem(BaseModel):
    id: uuid.UUID
    user_email: str
    event_type: str
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminPaymentAuditLogsResponse(BaseModel):
    items: List[AdminPaymentAuditLogItem]
    total: int
    page: int
    limit: int


