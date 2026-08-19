import uuid
from datetime import datetime, timezone
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Text, ForeignKey, DateTime, Enum, Boolean, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.connection import Base
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona, TokenManagementLevel

if TYPE_CHECKING:
    from app.models.user import User
    from app.models.session import Session
    from app.models.project_document import ProjectDocument
    from app.models.quiz import ProjectQuiz

class CurriculumOption(Base):
    __tablename__ = "curriculum_options"

    code: Mapped[str] = mapped_column(String, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    is_priority: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    
    prior_knowledge: Mapped[PriorKnowledgeLevel] = mapped_column(Enum(PriorKnowledgeLevel), default=PriorKnowledgeLevel.NONE, nullable=False)
    language: Mapped[TutorLanguage] = mapped_column(Enum(TutorLanguage), default=TutorLanguage.ENGLISH, nullable=False)
    tutor_persona: Mapped[Optional[TutorPersona]] = mapped_column(Enum(TutorPersona), default=TutorPersona.ENCOURAGING, nullable=True)
    tutor_voice: Mapped[str] = mapped_column(String, default="en_US-kusal-medium", nullable=False)
    max_tokens_level: Mapped[TokenManagementLevel] = mapped_column(Enum(TokenManagementLevel), default=TokenManagementLevel.MEDIUM, nullable=False)

    # Scope metadata (previously in question_analyzers table)
    subject: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    grade_level: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    curriculum: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    # Timeout Configuration
    ping_timeout_seconds: Mapped[int] = mapped_column(Integer, default=20, nullable=False)
    session_timeout_seconds: Mapped[int] = mapped_column(Integer, default=100, nullable=False)
    
    # Interaction Configuration
    vad_interruption: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)

    user: Mapped["User"] = relationship("User", back_populates="projects")
    sessions: Mapped[List["Session"]] = relationship("Session", back_populates="project", cascade="all, delete-orphan")
    documents: Mapped[List["ProjectDocument"]] = relationship("ProjectDocument", back_populates="project", cascade="all, delete-orphan")
    quizzes: Mapped[List["ProjectQuiz"]] = relationship("ProjectQuiz", back_populates="project", cascade="all, delete-orphan")
