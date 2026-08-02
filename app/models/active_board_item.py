import uuid
from typing import Optional
from datetime import datetime
from sqlalchemy import Column, String, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from sqlalchemy.sql import func
from app.db.connection import Base

class ActiveBoardItem(Base):
    """
    Stateful model representing an actively rendered item on the frontend blackboard.
    Items here are aggressively pruned based on grid limits and AI commands.
    """
    __tablename__ = "active_board_items"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    session_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    
    content_type: Mapped[str] = Column(String, nullable=False)  # type: ignore # 'text', 'image', 'graph', 'diagram'
    content: Mapped[str] = Column(String, nullable=False)  # type: ignore
    priority: Mapped[str] = Column(String, default="medium")  # type: ignore # 'low', 'medium', 'high'
    
    # Store dimensions for images/graphs if available
    width: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore
    height: Mapped[Optional[str]] = Column(String, nullable=True)  # type: ignore
    
    status: Mapped[str] = Column(String, default="visible", nullable=False, index=True)  # type: ignore # 'visible', 'hidden', 'archived'
    
    created_at: Mapped[Optional[datetime]] = Column(DateTime(timezone=True), server_default=func.now())  # type: ignore

    session = relationship("Session")


