import uuid
from sqlalchemy import Column, String, ForeignKey, Enum as SQLEnum
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.connection import Base
from app.common.enums import Provider

class UserConnector(Base):
    __tablename__ = "user_connectors"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    provider = Column(SQLEnum(Provider), nullable=False)
    provider_id = Column(String, index=True, nullable=False)

    user = relationship("User", back_populates="connectors")
