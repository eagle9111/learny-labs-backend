import uuid
import enum
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Integer, Float, Boolean, Enum, ForeignKey, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base

class PriorKnowledgeLevel(enum.Enum):
    NONE = "none"
    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"

class TutorLanguage(enum.Enum):
    ENGLISH = "english"
    SPANISH = "spanish"
    FRENCH = "french"
    GERMAN = "german"
    ARABIC = "arabic"

class TutorPersona(enum.Enum):
    ENCOURAGING = "encouraging"
    STRICT = "strict"
    SOCRATIC = "socratic"

class AIState(enum.Enum):
    SETUP = "setup"
    LISTENING = "listening"
    THINKING = "thinking"
    SPEAKING = "speaking"

class Session(Base):
    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    project_id: Mapped[Optional[uuid.UUID]] = Column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="CASCADE"), nullable=True, index=True)  # type: ignore
    name: Mapped[str] = Column(String, nullable=False)  # type: ignore
    
    max_time_minutes: Mapped[int] = Column(Integer, default=15, nullable=False)  # type: ignore
    time_consumed_minutes: Mapped[float] = Column(Float, default=0.0, nullable=False)  # type: ignore
    learning_goal: Mapped[str] = Column(String, nullable=False)  # type: ignore
    
    input_tokens: Mapped[int] = Column(Integer, default=0, nullable=False)  # type: ignore
    output_tokens: Mapped[int] = Column(Integer, default=0, nullable=False)  # type: ignore
    auto_ping_count: Mapped[int] = Column(Integer, default=0, nullable=False)  # type: ignore
    
    is_flagged: Mapped[bool] = Column(Boolean, default=False, nullable=False, server_default="false")  # type: ignore
    flag_reason: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore
    flagged_at: Mapped[Optional[datetime]] = Column(DateTime, nullable=True)  # type: ignore
    token_allowance_addon: Mapped[int] = Column(Integer, default=0, nullable=False, server_default="0")  # type: ignore
    unbanned_token_floor: Mapped[int] = Column(Integer, default=0, nullable=False, server_default="0")  # type: ignore
    unbanned_at: Mapped[Optional[datetime]] = Column(DateTime, nullable=True)  # type: ignore
    
    last_resumed_at: Mapped[Optional[datetime]] = Column(DateTime, nullable=True)  # type: ignore
    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    user = relationship("User", back_populates="sessions", passive_deletes=True)
    project = relationship("Project", back_populates="sessions")
    memory = relationship("SessionMemory", back_populates="session", uselist=False, cascade="all, delete-orphan")
    lesson_plan = relationship("SessionLessonPlan", back_populates="session", uselist=False, cascade="all, delete-orphan")
    report = relationship("SessionReport", back_populates="session", uselist=False, cascade="all, delete-orphan")
    transcripts = relationship("SessionTranscript", back_populates="session", cascade="all, delete-orphan", order_by="SessionTranscript.created_at")
    board_notes = relationship("SessionBoardNote", back_populates="session", cascade="all, delete-orphan", order_by="SessionBoardNote.note_index")

    __table_args__ = (
        Index("idx_sessions_user_created", "user_id", "created_at"),
        Index("idx_sessions_project_created", "project_id", "created_at"),
    )
