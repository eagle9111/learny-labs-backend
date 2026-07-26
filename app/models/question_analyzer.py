import uuid
import enum
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, Boolean, ForeignKey, DateTime, Index, Enum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base

class Subject(enum.Enum):
    # Elementary
    READING = "reading"
    WRITING = "writing"
    SPELLING = "spelling"
    SOCIAL_STUDIES = "social_studies"
    ART = "art"
    
    # Middle/High School
    MATH = "math"
    SCIENCE = "science"
    PHYSICS = "physics"
    CHEMISTRY = "chemistry"
    BIOLOGY = "biology"
    HISTORY = "history"
    GEOGRAPHY = "geography"
    ENGLISH = "english"
    ARABIC = "arabic"
    COMPUTER_SCIENCE = "computer_science"
    
    # University
    CALCULUS = "calculus"
    LINEAR_ALGEBRA = "linear_algebra"
    MECHANICS = "mechanics"
    THERMODYNAMICS = "thermodynamics"
    ORGANIC_CHEMISTRY = "organic_chemistry"
    BIOCHEMISTRY = "biochemistry"
    ECONOMICS = "economics"
    PSYCHOLOGY = "psychology"
    LITERATURE = "literature"
    MEDICINE = "medicine"
    ENGINEERING = "engineering"
    
    # Institute (معهد)
    VOCATIONAL_TRAINING = "vocational_training"
    ACCOUNTING = "accounting"
    BUSINESS_ADMINISTRATION = "business_administration"
    MARKETING = "marketing"
    WEB_DEVELOPMENT = "web_development"
    PROGRAMMING = "programming"
    
    # Fallback
    OTHER = "other"
    GENERAL = "general"

class GradeLevel(enum.Enum):
    ELEMENTARY = "elementary"
    MIDDLE_SCHOOL = "middle_school"
    HIGH_SCHOOL = "high_school"
    INSTITUTE = "institute"
    UNIVERSITY = "university"

class Curriculum(enum.Enum):
    SAUDI = "saudi"
    EGYPTIAN = "egyptian"
    EMIRATI = "emirati"
    AMERICAN = "american"
    BRITISH = "british"
    GENERAL = "general"

class QuestionAnalyzer(Base):
    __tablename__ = "question_analyzers"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    session_id: Mapped[Optional[uuid.UUID]] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=True, unique=True, index=True)  # type: ignore
    
    subject: Mapped[Optional[Subject]] = Column(Enum(Subject), nullable=True)  # type: ignore
    grade_level: Mapped[Optional[GradeLevel]] = Column(Enum(GradeLevel), nullable=True)  # type: ignore
    curriculum: Mapped[Optional[Curriculum]] = Column(Enum(Curriculum), nullable=True)  # type: ignore
    learning_objectives: Mapped[Optional[str]] = Column(Text, nullable=True)  # type: ignore
    is_determined: Mapped[bool] = Column(Boolean, default=False, nullable=False)  # type: ignore
    
    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc), nullable=False)  # type: ignore

    session = relationship("Session", back_populates="question_analyzer")
    user = relationship("User", back_populates="question_analyzers")

    __table_args__ = (
        Index("idx_question_analyzer_session_id", "session_id"),
        Index("idx_question_analyzer_user_id", "user_id"),
    )
