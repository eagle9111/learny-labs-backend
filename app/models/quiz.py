import uuid
from datetime import datetime, timezone
from typing import Optional, List, Dict, Any, TYPE_CHECKING
from sqlalchemy import String, Text, ForeignKey, DateTime, Enum, Integer, JSON, Boolean, Float, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.connection import Base
from app.common.enums import QuizDifficulty, QuizStatus

if TYPE_CHECKING:
    from app.models.project import Project
    from app.models.user import User
    from app.models.session import Session


class ProjectQuiz(Base):
    __tablename__ = "quizzes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    project_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("projects.id", ondelete="SET NULL"), nullable=True, index=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)

    title: Mapped[str] = mapped_column(String, nullable=False)
    prompt: Mapped[str] = mapped_column(Text, nullable=False)
    difficulty: Mapped[QuizDifficulty] = mapped_column(
        Enum(QuizDifficulty, values_callable=lambda x: [e.value for e in x]),
        default=QuizDifficulty.MEDIUM,
        nullable=False
    )
    
    curriculum: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    language: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    grade_level: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    
    max_questions: Mapped[int] = mapped_column(Integer, default=10, nullable=False)
    status: Mapped[QuizStatus] = mapped_column(
        Enum(QuizStatus, values_callable=lambda x: [e.value for e in x]),
        default=QuizStatus.READY,
        nullable=False
    )

    # If the session is deleted, do NOT delete the quiz; set foreign key to NULL
    context_session_id: Mapped[Optional[uuid.UUID]] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("sessions.id", ondelete="SET NULL"),
        nullable=True,
        index=True
    )

    error_message: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    saved_answers: Mapped[Optional[Dict[str, str]]] = mapped_column(JSON, nullable=True)
    seconds_elapsed: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_completed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    has_completed_once: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    score: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    percentage: Mapped[Optional[float]] = mapped_column(Float, nullable=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        nullable=False
    )

    project: Mapped[Optional["Project"]] = relationship("Project", back_populates="quizzes", passive_deletes=True)
    user: Mapped["User"] = relationship("User", back_populates="quizzes", passive_deletes=True)
    context_session: Mapped[Optional["Session"]] = relationship("Session", passive_deletes=True)
    questions: Mapped[List["QuizQuestion"]] = relationship(
        "QuizQuestion",
        back_populates="quiz",
        cascade="all, delete-orphan",
        order_by="QuizQuestion.question_order"
    )

    __table_args__ = (
        Index("idx_quizzes_project_created", "project_id", "created_at"),
        Index("idx_quizzes_user_created", "user_id", "created_at"),
    )

    @property
    def total_questions(self) -> int:
        if "questions" in self.__dict__ and isinstance(self.__dict__["questions"], list):
            return len(self.__dict__["questions"])
        return 0

    @property
    def estimated_total_seconds(self) -> int:
        if "questions" in self.__dict__ and isinstance(self.__dict__["questions"], list):
            return sum((getattr(q, "estimated_seconds", 60) or 60) for q in self.__dict__["questions"])
        max_q = getattr(self, "max_questions", 10)
        if isinstance(max_q, int) and max_q > 0:
            return max_q * 60
        return 600


class QuizQuestion(Base):
    __tablename__ = "quiz_questions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    quiz_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("quizzes.id", ondelete="CASCADE"),
        nullable=False,
        index=True
    )

    question_order: Mapped[int] = mapped_column(Integer, nullable=False)
    question_text: Mapped[str] = mapped_column(Text, nullable=False)

    # List of options: [{"id": "A", "text": "Option A"}, ...]
    options: Mapped[List[Dict[str, Any]]] = mapped_column(JSON, nullable=False)
    correct_option_id: Mapped[str] = mapped_column(String, nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)

    difficulty: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    topic: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    estimated_seconds: Mapped[int] = mapped_column(Integer, default=60, nullable=False)

    created_at: Mapped[datetime] = mapped_column(
        DateTime,
        default=lambda: datetime.now(timezone.utc).replace(tzinfo=None),
        nullable=False
    )

    # Relationships
    quiz: Mapped["ProjectQuiz"] = relationship("ProjectQuiz", back_populates="questions")
