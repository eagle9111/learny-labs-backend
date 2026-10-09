import uuid
from datetime import datetime
from typing import Optional, List, TYPE_CHECKING
from sqlalchemy import String, Boolean, ForeignKey, Integer, DateTime, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.db.connection import Base
from app.common.enums import OrgUserRole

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
    from app.models.app_review import AppReview
    from app.models.payment_transaction import PaymentTransaction

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    pic: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    credits: Mapped[int] = mapped_column(Integer, default=0, server_default="0", nullable=False)
    
    # Age Verification & Parental Consent for Minor Safety
    age: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    is_minor: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    parental_consent_granted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false", nullable=False)
    parent_email: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    consent_recorded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    organization_id: Mapped[Optional[uuid.UUID]] = mapped_column(UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="SET NULL"), nullable=True, index=True)
    role: Mapped[OrgUserRole] = mapped_column(SQLEnum(OrgUserRole, values_callable=lambda x: [e.value for e in x], native_enum=False), default=OrgUserRole.STUDENT, nullable=False)
    initial_password: Mapped[Optional[str]] = mapped_column(String, nullable=True)

    connectors: Mapped[List["UserConnector"]] = relationship("UserConnector", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    sessions: Mapped[List["Session"]] = relationship("Session", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    projects: Mapped[List["Project"]] = relationship("Project", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    learning_profile: Mapped[Optional["UserLearningProfile"]] = relationship("UserLearningProfile", back_populates="user", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    user_persona_profile: Mapped[Optional["UserPersonaProfile"]] = relationship("UserPersonaProfile", back_populates="user", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    
    # Owned organization (if this user is an org owner)
    organization: Mapped[Optional["Organization"]] = relationship("Organization", back_populates="user", foreign_keys="[Organization.user_id]", uselist=False, cascade="all, delete-orphan", passive_deletes=True)
    
    # Organization this user belongs to as a student/instructor member
    member_of_organization: Mapped[Optional["Organization"]] = relationship("Organization", back_populates="members", foreign_keys=[organization_id])
    
    daily_token_usages: Mapped[List["UserDailyTokenUsage"]] = relationship("UserDailyTokenUsage", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    quizzes: Mapped[List["ProjectQuiz"]] = relationship("ProjectQuiz", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    documents: Mapped[List["ProjectDocument"]] = relationship("ProjectDocument", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    app_reviews: Mapped[List["AppReview"]] = relationship("AppReview", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)
    payment_transactions: Mapped[List["PaymentTransaction"]] = relationship("PaymentTransaction", back_populates="user", cascade="all, delete-orphan", passive_deletes=True)

