import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, ForeignKey, DateTime, Enum, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base
from app.common.enums import LearningStyle, PreferredPace

class UserLearningProfile(Base):
    __tablename__ = "user_learning_profiles"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)  # type: ignore

    learning_style: Mapped[LearningStyle] = Column(Enum(LearningStyle), default=LearningStyle.UNKNOWN, nullable=False)  # type: ignore
    preferred_pace: Mapped[PreferredPace] = Column(Enum(PreferredPace), default=PreferredPace.ADAPTIVE, nullable=False)  # type: ignore
    
    interests: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    strengths: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    weaknesses: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    goals: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    user = relationship("User", back_populates="learning_profile", passive_deletes=True)

    __table_args__ = (
        Index("idx_learning_profile_user_id", "user_id"),
    )
