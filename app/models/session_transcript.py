import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Text, ForeignKey, DateTime, Index, Integer
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship
from app.db.connection import Base

class SessionTranscript(Base):
    __tablename__ = "session_transcripts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)
    session_id = Column(UUID(as_uuid=True), ForeignKey("sessions.id", ondelete="CASCADE"), nullable=False, index=True)
    sender = Column(String, nullable=False)  # 'user' or 'ai'
    text = Column(Text, nullable=False)
    input_tokens = Column(Integer, default=0, nullable=False, server_default="0")
    output_tokens = Column(Integer, default=0, nullable=False, server_default="0")
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)

    session = relationship("Session", back_populates="transcripts")

    __table_args__ = (
        Index("idx_session_transcripts_session_id", "session_id", "created_at"),
    )
