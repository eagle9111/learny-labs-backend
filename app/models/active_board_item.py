import uuid
from sqlalchemy import Column, String, ForeignKey, DateTime
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.db.connection import Base

class ActiveBoardItem(Base):
    """
    Stateful model representing an actively rendered item on the frontend blackboard.
    Items here are aggressively pruned based on grid limits and AI commands.
    """
    __tablename__ = "active_board_items"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    
    content_type = Column(String, nullable=False) # 'text', 'image', 'graph', 'diagram'
    content = Column(String, nullable=False)
    priority = Column(String, default="medium") # 'low', 'medium', 'high'
    
    # Store dimensions for images/graphs if available
    width = Column(String, nullable=True)
    height = Column(String, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    session = relationship("Session")
