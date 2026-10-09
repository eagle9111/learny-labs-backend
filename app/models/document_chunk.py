"""
Document Chunk Model for Hybrid RAG (Semantic + Lexical Keyword Search).
Stores 768-dimensional vector embeddings as JSON array for 100% database portability.
"""

import uuid
from datetime import datetime, timezone
from typing import Optional, List
from sqlalchemy import Column, Integer, Text, ForeignKey, DateTime, Index, JSON
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, relationship
from app.db.connection import Base


class DocumentChunk(Base):
    """
    Chunked representation of student uploaded study materials.
    Stores dense 768-dimensional embeddings for semantic similarity alongside
    normalized text content for lexical full-text search.
    """
    __tablename__ = "document_chunks"

    id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, index=True)  # type: ignore
    document_id: Mapped[uuid.UUID] = Column(UUID(as_uuid=True), ForeignKey("project_documents.id", ondelete="CASCADE"), nullable=False, index=True)  # type: ignore
    chunk_index: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    page_number: Mapped[int] = Column(Integer, nullable=False, default=1, index=True)  # type: ignore
    
    content: Mapped[str] = Column(Text, nullable=False)  # type: ignore
    token_count: Mapped[int] = Column(Integer, nullable=False, default=0)  # type: ignore
    
    # 768-dimensional vector embedding stored as JSON array for 100% database portability
    embedding: Mapped[Optional[List[float]]] = Column(JSON, nullable=True)  # type: ignore

    metadata_json: Mapped[Optional[dict]] = Column(JSON, nullable=True)  # type: ignore
    
    created_at: Mapped[datetime] = Column(DateTime, default=lambda: datetime.now(timezone.utc).replace(tzinfo=None), nullable=False)  # type: ignore

    document = relationship("ProjectDocument", backref="chunks", passive_deletes=True)

    __table_args__ = (
        Index("idx_document_chunk_doc_page", "document_id", "page_number"),
        Index("idx_document_chunk_doc_index", "document_id", "chunk_index"),
    )
