import uuid
from typing import Optional, TYPE_CHECKING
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

class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    email: Mapped[str] = mapped_column(String, unique=True, index=True, nullable=False)
    full_name: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    pic: Mapped[Optional[str]] = mapped_column(String, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    connectors = relationship("UserConnector", back_populates="user", cascade="all, delete")
    sessions = relationship("Session", back_populates="user", cascade="all, delete")
    projects = relationship("Project", back_populates="user", cascade="all, delete")
    learning_profile = relationship("UserLearningProfile", back_populates="user", uselist=False, cascade="all, delete")
    user_persona_profile = relationship("UserPersonaProfile", back_populates="user", uselist=False, cascade="all, delete")

