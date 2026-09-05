import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import String, Float, Integer, Boolean, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.db.connection import Base

class PricingPlan(Base):
    __tablename__ = "pricing_plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False, default="Credit Pack")
    credits: Mapped[int] = mapped_column(Integer, nullable=False)
    price_usd: Mapped[float] = mapped_column(Float, nullable=False)
    category: Mapped[str] = mapped_column(String, default="users", nullable=False, index=True)
    
    # Sale & Discount settings
    is_sale_active: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    sale_price_usd: Mapped[Optional[float]] = mapped_column(Float, nullable=True)
    sale_discount_percent: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sale_start_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    sale_end_date: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    badge_text: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    # Live visual calculations & text
    session_time_estimate: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    mcq_estimate: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    # Sorting & Display
    display_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)
