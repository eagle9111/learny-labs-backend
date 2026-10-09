import uuid
from typing import Optional
from datetime import datetime
from sqlalchemy import Column, String, Text, ForeignKey, DateTime, Index
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from sqlalchemy.sql import func
from app.db.connection import Base

class SessionBoardHistory(Base):
    """
    Audit and state transition history log for classroom blackboard items.
    Tracks addition, removal (soft-hiding), restoration, modification, and clearing of items.
    Enables instant AI undo/redo and rich before/after memory context.
    """
    __tablename__ = "session_board_histories"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    session_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    
    item_id: Mapped[Optional[str]] = Column(String, nullable=True, index=True)  # type: ignore
    action: Mapped[str] = Column(String, nullable=False)  # type: ignore # 'add', 'remove', 'hide', 'restore', 'clear', 'modify', 'undo', 'redo'
    content_type: Mapped[str] = Column(String, nullable=False)  # type: ignore # 'text', 'image', 'graph', 'diagram', 'formula', 'json_table', 'json_chart', 'mermaid_diagram'
    content: Mapped[str] = Column(Text, nullable=False)  # type: ignore
    previous_content: Mapped[Optional[str]] = Column(Text, nullable=True)  # type: ignore
    
    status: Mapped[str] = Column(String, default="success", server_default="success", nullable=False, index=True)  # type: ignore # 'success', 'working', 'failed', 'error'
    status_before: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore # 'visible', 'hidden', 'none'
    status_after: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore # 'visible', 'hidden', 'archived'
    
    created_at: Mapped[datetime] = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)  # type: ignore

    session = relationship("Session")

    __table_args__ = (
        Index("idx_session_board_history_lookup", "session_id", "created_at"),
    )

