import uuid
from datetime import datetime, timezone
from typing import Optional
from sqlalchemy import Column, String, Text, Integer, ForeignKey, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base

class SessionMemory(Base):
    __tablename__ = "session_memories"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    session_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, unique=True, index=True)  # type: ignore
    
    topics_mastered: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    topics_pending: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    detected_misconceptions: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    quiz_total: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    quiz_correct: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    summary: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    greeting_context: Mapped[Optional[str]] = Column(Text, nullable=True, default="")  # type: ignore
    last_board_hash: Mapped[Optional[str]] = Column(String(32), nullable=True, default="")  # type: ignore
    current_document_id: Mapped[Optional[uuid.UUID]] = Column(UUID(as_uuid=True), nullable=True)  # type: ignore
    current_page: Mapped[Optional[int]] = Column(Integer, nullable=True, default=1)  # type: ignore
    
    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
    updated_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), onupdate=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    session = relationship("Session", back_populates="memory")

    __table_args__ = (
        Index("idx_session_memory_session_id", "session_id"),
    )
