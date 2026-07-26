import uuid
import enum
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Integer, Enum, ForeignKey, DateTime, Index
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
    name: Mapped[str] = Column(String, nullable=False)  # type: ignore
    
    prior_knowledge: Mapped[PriorKnowledgeLevel] = Column(Enum(PriorKnowledgeLevel), default=PriorKnowledgeLevel.NONE, nullable=False)  # type: ignore
    language: Mapped[TutorLanguage] = Column(Enum(TutorLanguage), default=TutorLanguage.ENGLISH, nullable=False)  # type: ignore
    learning_goal: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore
    tutor_persona: Mapped[Optional[TutorPersona]] = Column(Enum(TutorPersona), default=TutorPersona.ENCOURAGING, nullable=True)  # type: ignore
    max_time_minutes: Mapped[int] = Column(Integer, default=15, nullable=False)  # type: ignore
    time_consumed_minutes: Mapped[int] = Column(Integer, default=0, nullable=False)  # type: ignore
    
    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)  # type: ignore

    user = relationship("User", back_populates="sessions")
    documents = relationship("SessionDocument", back_populates="session", cascade="all, delete-orphan")
    memory = relationship("SessionMemory", back_populates="session", uselist=False, cascade="all, delete-orphan")
    question_analyzer = relationship("QuestionAnalyzer", back_populates="session", uselist=False, cascade="all, delete-orphan")
    transcripts = relationship("SessionTranscript", back_populates="session", cascade="all, delete-orphan", order_by="SessionTranscript.created_at")
    board_notes = relationship("SessionBoardNote", back_populates="session", cascade="all, delete-orphan", order_by="SessionBoardNote.note_index")

    __table_args__ = (
        Index("idx_sessions_user_created", "user_id", "created_at"),
    )

