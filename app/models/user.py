import uuid
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.connection import Base

if TYPE_CHECKING:
    from app.models.user_connector import UserConnector
    from app.models.session import Session
    from app.models.project import Project
    from app.models.user_learning_profile import UserLearningProfile
    from app.models.user_persona_profile import UserPersonaProfile
    from app.models.organization import Organization
    from app.models.user_daily_token_usage import UserDailyTokenUsage
    from app.models.quiz import ProjectQuiz
    from app.models.project_document import ProjectDocument

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    pic: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    connectors: Mapped[List["UserConnector"]] = relationship("UserConnector", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    sessions: Mapped[List["Session"]] = relationship("Session", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    projects: Mapped[List["Project"]] = relationship("Project", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    learning_profile: Mapped[Optional["UserLearningProfile"]] = relationship("UserLearningProfile", back_populates="user", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    user_persona_profile: Mapped[Optional["UserPersonaProfile"]] = relationship("UserPersonaProfile", back_populates="user", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    organization: Mapped[Optional["Organization"]] = relationship("Organization", back_populates="user", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    daily_token_usages: Mapped[List["UserDailyTokenUsage"]] = relationship("UserDailyTokenUsage", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    quizzes: Mapped[List["ProjectQuiz"]] = relationship("ProjectQuiz", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    documents: Mapped[List["ProjectDocument"]] = relationship("ProjectDocument", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)

