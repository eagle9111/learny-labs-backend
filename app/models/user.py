import uuid
from sqlalchemy import Column, String, Boolean
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.connection import Base

class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    full_name = Column(String, nullable=True)
    pic = Column(String, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)

    connectors = relationship("UserConnector", back_populates="user", cascade="all, delete")
    sessions = relationship("Session", back_populates="user", cascade="all, delete")
    projects = relationship("Project", back_populates="user", cascade="all, delete")
    learning_profile = relationship("UserLearningProfile", back_populates="user", uselist=False, cascade="all, delete")
    user_persona_profile = relationship("UserPersonaProfile", back_populates="user", uselist=False, cascade="all, delete")
