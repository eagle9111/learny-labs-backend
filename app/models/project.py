import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, ForeignKey, DateTime, Enum, Boolean, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona, TokenManagementLevel, AgentMode
import enum

class CurriculumOption(Base):
    __tablename__ = "curriculum_options"

    code: Mapped[str] = Column(String, primary_key=True, index=True)  # type: ignore
    name: Mapped[str] = Column(String, nullable=False)  # type: ignore
    label: Mapped[str] = Column(String, nullable=False)  # type: ignore
    is_priority: Mapped[bool] = Column(Boolean, default=False, nullable=False)  # type: ignore

class Project(Base):
    __tablename__ = "projects"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    name: Mapped[str] = Column(String, nullable=False)  # type: ignore
    
    prior_knowledge: Mapped[PriorKnowledgeLevel] = Column(Enum(PriorKnowledgeLevel), default=PriorKnowledgeLevel.NONE, nullable=False)  # type: ignore
    language: Mapped[TutorLanguage] = Column(Enum(TutorLanguage), default=TutorLanguage.ENGLISH, nullable=False)  # type: ignore
    tutor_persona: Mapped[TutorPersona] = Column(Enum(TutorPersona), default=TutorPersona.ENCOURAGING, nullable=True)  # type: ignore
    agent_mode: Mapped[AgentMode] = Column(Enum(AgentMode), default=AgentMode.NORMAL, nullable=False)  # type: ignore
    tutor_voice: Mapped[str] = Column(String, default="en_us_male", nullable=False)  # type: ignore
    max_tokens_level: Mapped[TokenManagementLevel] = Column(Enum(TokenManagementLevel), default=TokenManagementLevel.MEDIUM, nullable=False)  # type: ignore

    # Scope metadata (previously in question_analyzers table)
    subject: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore
    grade_level: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore
    curriculum: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore

    # Timeout Configuration
    ping_timeout_seconds: Mapped[int] = Column(Integer, default=20, nullable=False)  # type: ignore
    session_timeout_seconds: Mapped[int] = Column(Integer, default=100, nullable=False)  # type: ignore
    
    # Interaction Configuration
    vad_interruption: Mapped[bool] = Column(Boolean, default=True, nullable=False)  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    user = relationship("User", back_populates="projects")
    sessions = relationship("Session", back_populates="project", cascade="all, delete-orphan")
    documents = relationship("ProjectDocument", back_populates="project", cascade="all, delete-orphan")
