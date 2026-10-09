import uuid
from sqlalchemy import Column, String, ForeignKey, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.connection import Base

class SessionImage(Base):
    """
    Standalone table to store images fetched by the AI during a session.
    These are deliberately excluded from the AI's memory context to avoid noise.
    """
    __tablename__ = "session_images"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    
    title = Column(String, nullable=False)
    image_url = Column(String, nullable=False)
    status = Column(String, default="success", server_default="success", nullable=False, index=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    session = relationship("Session")

    __table_args__ = (
        Index("idx_session_images_session_created", "session_id", "created_at"),
    )
