import uuid
from datetime import datetime
from typing import Optional, Dict, Any
from sqlalchemy import String, Text, Boolean, DateTime, ForeignKey, Enum as SQLEnum, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import func
from app.db.connection import Base
from app.common.enums import NotificationType, NotificationStatus


class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    
    type: Mapped[NotificationType] = mapped_column(
        SQLEnum(NotificationType, values_callable=lambda x: [e.value for e in x], native_enum=False),
        default=NotificationType.GENERAL,
        nullable=False,
        index=True,
    )
    
    status: Mapped[NotificationStatus] = mapped_column(
        SQLEnum(NotificationStatus, values_callable=lambda x: [e.value for e in x], native_enum=False),
        default=NotificationStatus.PENDING,
        nullable=False,
        index=True,
    )

    title: Mapped[str] = mapped_column(String, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    data: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)

    # Who sent this notification (null = system / admin broadcast)
    sender_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Who should receive this (null = admin inbox OR broadcast to all users)
    recipient_user_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )

    organization_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=True, index=True
    )

    # For reply chains - links to original notification
    parent_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("notifications.id", ondelete="SET NULL"), nullable=True, index=True
    )

    # Is this from admin (True) or from user (False)
    is_from_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Is this a broadcast to all users
    is_broadcast: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Soft delete flags
    is_deleted_by_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_deleted_by_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    # Legacy fields kept for backward compat with existing data
    admin_reply: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    replied_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    replied_by_admin_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    is_read_by_admin: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False, index=True)
    is_read_by_user: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)

    # Relationships
    sender_user = relationship("User", foreign_keys=[sender_user_id], passive_deletes=True)
    recipient_user = relationship("User", foreign_keys=[recipient_user_id], passive_deletes=True)
    organization = relationship("Organization", foreign_keys=[organization_id], passive_deletes=True)
    replied_by_admin = relationship("User", foreign_keys=[replied_by_admin_id], passive_deletes=True)
    parent = relationship("Notification", remote_side=[id], foreign_keys=[parent_id])
