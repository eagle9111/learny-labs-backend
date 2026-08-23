import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, ForeignKey, Enum, DateTime, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base
from app.common.enums import (
    FrustrationTolerance,
    AttentionSpan,
    MotivationLevel,
    FeedbackStyle,
    CommunicationStyle,
)

class UserPersonaProfile(Base):
    __tablename__ = "user_persona_profiles"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)  # type: ignore

    understanding_confidence: Mapped[int] = Column(Integer, default=0, nullable=False)  # type: ignore
    
    frustration_tolerance: Mapped[FrustrationTolerance] = Column(Enum(FrustrationTolerance), default=FrustrationTolerance.MEDIUM, nullable=False)  # type: ignore
    attention_span: Mapped[AttentionSpan] = Column(Enum(AttentionSpan), default=AttentionSpan.AVERAGE, nullable=False)  # type: ignore
    motivation_level: Mapped[MotivationLevel] = Column(Enum(MotivationLevel), default=MotivationLevel.MEDIUM, nullable=False)  # type: ignore
    preferred_feedback_style: Mapped[FeedbackStyle] = Column(Enum(FeedbackStyle), default=FeedbackStyle.GENTLE, nullable=False)  # type: ignore
    communication_style: Mapped[CommunicationStyle] = Column(Enum(CommunicationStyle), default=CommunicationStyle.DETAILED, nullable=False)  # type: ignore
    
    custom_observations: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    user = relationship("User", back_populates="user_persona_profile", passive_deletes=True)
