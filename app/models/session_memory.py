import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Text, ForeignKey, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.connection import Base

class SessionMemory(Base):
    __tablename__ = "session_memories"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)
    
    topics_mastered = Column(Text, nullable=True, default="")  # What student has learned/mastered
    topics_pending = Column(Text, nullable=True, default="")   # What student still needs to learn/struggles with
    summary = Column(Text, nullable=True, default="")          # Overall summary of lesson progress
    greeting_context = Column(Text, nullable=True, default="") # Warm custom greeting memory context
    
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)
    updated_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)

    session = relationship("Session", back_populates="memory")

    __table_args__ = (
        Index("idx_session_memory_session_id", "session_id"),
    )
