import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, Integer, ForeignKey, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base


class SessionReport(Base):
    __tablename__ = "session_reports"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    session_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)  # type: ignore

    topics_covered: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    topics_mastered: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    topics_for_review: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    quiz_total: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    quiz_correct: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    lesson_plan_progress: Mapped[Optional[str]] = Column(String, nullable=True, default="")  # type: ignore
    key_takeaways: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    suggested_next_steps: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    duration_minutes: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    session = relationship("Session", back_populates="report")

    __table_args__ = (
        Index("idx_session_report_session_id", "session_id"),
    )
