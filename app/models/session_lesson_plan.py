import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, Integer, ForeignKey, DateTime, Enum, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base
from app.common.enums import LessonPlanStatus


class SessionLessonPlan(Base):
    __tablename__ = "session_lesson_plans"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    session_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)  # type: ignore

    plan_json: Mapped[str] = Column(Text, nullable=False)  # type: ignore
    current_step: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    total_steps: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    status: Mapped[LessonPlanStatus] = Column(Enum(LessonPlanStatus), default=LessonPlanStatus.ACTIVE, nullable=False)  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    session = relationship("Session", back_populates="lesson_plan")

    __table_args__ = (
        Index("idx_lesson_plan_session_id", "session_id"),
    )
