"""
Relational Schema for Concept Graphs, Bayesian Knowledge Tracing (BKT),
Spaced Repetition, and Structured Student Misconceptions.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import (
    Column,
    String,
    Text,
    Integer,
    Float,
    Boolean,
    ForeignKey,
    DateTime,
    Index,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base


class Concept(Base):
    """Core domain concept in the curriculum knowledge graph (DAG node)."""
    __tablename__ = "concepts"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    name: Mapped[str] = Column(String(150), nullable=False)  # type: ignore
    slug: Mapped[str] = Column(String(150), nullable=False, unique=True, index=True)  # type: ignore
    subject: Mapped[str] = Column(String(100), nullable=False, default="general", index=True)  # type: ignore
    description: Mapped[Optional[str]] = Column(Text, nullable=True)  # type: ignore
    difficulty_level: Mapped[float] = Column(Float, nullable=False, default=0.5)  # 0.0 (easiest) to 1.0 (hardest)  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    # Relationships
    prerequisites = relationship(
        "ConceptPrerequisite",
        foreign_keys="ConceptPrerequisite.concept_id",
        back_populates="concept",
        cascade="all, delete-orphan"
    )
    required_by = relationship(
        "ConceptPrerequisite",
        foreign_keys="ConceptPrerequisite.prerequisite_id",
        back_populates="prerequisite",
        cascade="all, delete-orphan"
    )
    masteries = relationship("StudentConceptMastery", back_populates="concept", cascade="all, delete-orphan")


class ConceptPrerequisite(Base):
    """Directed edge in the Concept DAG defining prerequisite dependencies."""
    __tablename__ = "concept_prerequisites"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)  # type: ignore
    concept_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    prerequisite_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    weight: Mapped[float] = Column(Float, default=1.0, nullable=False)  # type: ignore

    concept = relationship("Concept", foreign_keys=[concept_id], back_populates="prerequisites")
    prerequisite = relationship("Concept", foreign_keys=[prerequisite_id], back_populates="required_by")

    __table_args__ = (
        UniqueConstraint("concept_id", "prerequisite_id", name="uq_concept_prerequisite"),
    )


class StudentConceptMastery(Base):
    """Bayesian Knowledge Tracing (BKT) and Spaced Repetition (FSRS/SM-2) tracking record."""
    __tablename__ = "student_concept_mastery"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    concept_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore

    # Bayesian Knowledge Tracing Probability: P(Mastery) in [0.0, 1.0]
    p_mastery: Mapped[float] = Column(Float, nullable=False, default=0.10)  # type: ignore
    total_attempts: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    correct_attempts: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    streak: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore

    # Spaced Repetition Scheduling
    stability: Mapped[float] = Column(Float, nullable=False, default=1.0)  # Days until retention probability drops  # type: ignore
    difficulty: Mapped[float] = Column(Float, nullable=False, default=5.0)  # Scale: 1.0 (easy) to 10.0 (hard)  # type: ignore
    last_attempt_at: Mapped[Optional[datetime]] = Column(DateTime, nullable=True)  # type: ignore
    next_review_due: Mapped[Optional[datetime]] = Column(DateTime, nullable=True, index=True)  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    concept = relationship("Concept", back_populates="masteries")

    __table_args__ = (
        UniqueConstraint("user_id", "concept_id", name="uq_user_concept_mastery"),
        Index("idx_mastery_user_concept", "user_id", "concept_id"),
        Index("idx_mastery_review_due", "user_id", "next_review_due"),
    )


class StudentMisconception(Base):
    """Structured relational persistence for student misconceptions."""
    __tablename__ = "student_misconceptions"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    user_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    session_id: Mapped[Optional[uuid.UUID]] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="SET NULL"), nullable=True, index=True)  # type: ignore
    concept_id: Mapped[Optional[uuid.UUID]] = Column(UUID(as_uuid=True), ForeignKey("concepts.id", ondelete="SET NULL"), nullable=True, index=True)  # type: ignore

    misconception_name: Mapped[str] = Column(String(200), nullable=False)  # type: ignore
    description: Mapped[Optional[str]] = Column(Text, nullable=True)  # type: ignore
    context_observed: Mapped[Optional[str]] = Column(Text, nullable=True)  # e.g. "Confused product rule with chain rule on f(x)=x*sin(x)"  # type: ignore
    occurrence_count: Mapped[int] = Column(Integer, nullable=False, default=1)  # type: ignore
    is_resolved: Mapped[bool] = Column(Boolean, nullable=False, default=False)  # type: ignore
    resolved_at: Mapped[Optional[datetime]] = Column(DateTime, nullable=True)  # type: ignore

    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    __table_args__ = (
        Index("idx_misconception_user_resolved", "user_id", "is_resolved"),
    )
