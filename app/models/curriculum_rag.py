import uuid
from typing import Optional, List
from datetime import datetime, timezone
from sqlalchemy import Column, String, Integer, DateTime, Text, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped
from app.db.connection import Base

class CurriculumDocument(Base):
    """
    RAG Storage model for national curriculum standards, syllabus objectives, 
    past exam question formats, and scoring rubrics.
    Stores 768-dimensional embeddings as JSON for maximum portability across 
    all PostgreSQL environments.
    """
    __tablename__ = "curriculum_documents"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    subject: Mapped[str] = Column(String(100), nullable=False, index=True)  # type: ignore
    grade_level: Mapped[str] = Column(String(50), nullable=True, index=True)  # type: ignore
    curriculum: Mapped[str] = Column(String(100), nullable=True, index=True)  # type: ignore
    country: Mapped[str] = Column(String(50), nullable=True, index=True)  # type: ignore
    topic: Mapped[str] = Column(String(200), nullable=True, index=True)  # type: ignore
    
    content: Mapped[str] = Column(Text, nullable=False)  # type: ignore
    metadata_json: Mapped[dict] = Column(JSON, nullable=True)  # type: ignore
    
    # 768-dimensional vector embedding stored as JSON array for 100% database portability
    embedding: Mapped[Optional[List[float]]] = Column(JSON, nullable=True)  # type: ignore
    
    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore
