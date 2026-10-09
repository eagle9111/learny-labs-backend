import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, TYPE_CHECKING
from sqlalchemy import String, Float, Integer, DateTime, ForeignKey, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.connection import Base
from app.common.enums import PaymentStatus, PaymentCurrency, PaymentProvider

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.pricing_plan import PricingPlan


class PaymentTransaction(Base):
    __tablename__ = "payment_transactions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    user_email: Mapped[str] = mapped_column(String, index=True, nullable=False)
    plan_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("pricing_plans.id", ondelete="SET NULL"), nullable=True, index=True)
    plan_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    external_id: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    provider: Mapped[str] = mapped_column(String, default=PaymentProvider.WHISH.value, nullable=False)
    amount: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String, default=PaymentCurrency.USD.value, nullable=False)
    status: Mapped[str] = mapped_column(String, default=PaymentStatus.PENDING.value, index=True, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    invoice: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    collect_url: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    payer_phone_number: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    idempotency_key: Mapped[Optional[str]] = mapped_column(String, index=True, nullable=True)

    
    # Audit, Device & Network metadata
    ip_address: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    user_agent: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    callback_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    
    # Error & Refund Tracking
    error_code: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    error_message: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    refund_reason: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    # Full Event Audit Trail & Raw Payloads
    audit_trail: Mapped[Optional[List[Dict[str, Any]]]] = mapped_column(JSON, default=list, nullable=True)
    raw_response: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    settled_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)

    user: Mapped["User"] = relationship("User", foreign_keys=[user_id], back_populates="payment_transactions", passive_deletes=True)
    plan: Mapped[Optional["PricingPlan"]] = relationship("PricingPlan", foreign_keys=[plan_id])
