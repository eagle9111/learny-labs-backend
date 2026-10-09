"""
Document RAG Service
Implements document chunking, dense 768-dim embeddings, and hybrid search
combining lexical BM25/keyword density with semantic vector cosine similarity via Reciprocal Rank Fusion (RRF).
"""

import math
import re
import uuid
import logging
from typing import List, Dict, Any, Optional
from sqlalchemy import select, delete, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.document_chunk import DocumentChunk
from app.core.llm_client import get_llm_client

logger = logging.getLogger(__name__)


def cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec1, vec2))
    mag1 = math.sqrt(sum(a * a for a in vec1))
    mag2 = math.sqrt(sum(b * b for b in vec2))
    if mag1 == 0 or mag2 == 0:
        return 0.0
    return dot_product / (mag1 * mag2)


def tokenize(text: str) -> list[str]:
    """Tokenize and normalize text into clean words."""
    return re.findall(r'\b\w+\b', text.lower())


def compute_lexical_score(query: str, text: str) -> float:
    """
    Computes keyword matching score based on term frequency and coverage.
    """
    q_tokens = tokenize(query)
    if not q_tokens:
        return 0.0
    t_tokens = tokenize(text)
    if not t_tokens:
        return 0.0

    t_set = set(t_tokens)
    matched = sum(1 for q in q_tokens if q in t_set)
    coverage = matched / len(set(q_tokens))

    # Frequency boost
    t_freq = sum(t_tokens.count(q) for q in q_tokens)
    frequency_factor = min(1.0, t_freq / (len(t_tokens) + 10))

    return 0.7 * coverage + 0.3 * frequency_factor


def chunk_text(text: str, chunk_size: int = 400, overlap: int = 50) -> list[str]:
    """
    Splits text into overlapping paragraph-aware or sentence-aware chunks.
    """
    if not text or not text.strip():
        return []

    words = text.split()
    if len(words) <= chunk_size:
        return [text.strip()]

    chunks = []
    step = max(1, chunk_size - overlap)
    for i in range(0, len(words), step):
        chunk_words = words[i:i + chunk_size]
        if not chunk_words:
            break
        chunk_str = " ".join(chunk_words).strip()
        if chunk_str:
            chunks.append(chunk_str)
        if i + chunk_size >= len(words):
            break

    return chunks


class DocumentRAGService:
    """Hybrid Document RAG Service with semantic vector cosine + lexical RRF fusion."""

    def __init__(self):
        self.embedding_model = "gemini-embedding-001"

    async def generate_embedding(self, text: str) -> Optional[List[float]]:
        if not text or not text.strip():
            return None
        try:
            client = get_llm_client()
            response = await client.aio.models.embed_content(
                model=self.embedding_model,
                contents=text[:2000]
            )
            if response.embeddings and len(response.embeddings) > 0:
                values = response.embeddings[0].values
                if values is not None:
                    return list(values)
            return None
        except Exception as e:
            logger.debug(f"[DocumentRAG] Embedding generation fallback: {e}")
            return None

    async def index_document_pages(
        self,
        db: AsyncSession,
        document_id: uuid.UUID,
        pages_content: list[dict[str, Any]]
    ) -> int:
        """
        Chunks pages for a document and stores them with embeddings.
        pages_content = [{"page_number": int, "text": str}]
        """
        # Delete old chunks if re-indexing
        await db.execute(delete(DocumentChunk).filter(DocumentChunk.document_id == document_id))

        total_chunks = 0
        chunk_idx = 0

        for page in pages_content:
            p_num = int(page.get("page_number", 1))
            text = str(page.get("text", "")).strip()
            if not text:
                continue

            page_chunks = chunk_text(text, chunk_size=350, overlap=50)
            for c_str in page_chunks:
                emb = await self.generate_embedding(c_str)
                d_chunk = DocumentChunk(
                    document_id=document_id,
                    chunk_index=chunk_idx,
                    page_number=p_num,
                    content=c_str,
                    token_count=len(c_str.split()),
                    embedding=emb,
                    metadata_json={"page": p_num, "word_count": len(c_str.split())}
                )
                db.add(d_chunk)
                chunk_idx += 1
                total_chunks += 1

        await db.commit()
        return total_chunks

    async def hybrid_search(
        self,
        db: AsyncSession,
        document_id: uuid.UUID,
        query: str,
        top_k: int = 5,
        semantic_weight: float = 0.6,
        lexical_weight: float = 0.4
    ) -> list[dict[str, Any]]:
        """
        Performs Reciprocal Rank Fusion (RRF) combining semantic embedding similarity
        and lexical keyword match score.
        """
        clean_q = query.strip()
        if not clean_q:
            return []

        # 1. Fetch chunks for target document
        stmt = select(DocumentChunk).filter(DocumentChunk.document_id == document_id)
        res = await db.execute(stmt)
        chunks = res.scalars().all()

        if not chunks:
            return []

        # 2. Compute query embedding
        q_emb = await self.generate_embedding(clean_q)

        # 3. Calculate scores
        scored_chunks = []
        for c in chunks:
            # Lexical score
            lex_score = compute_lexical_score(clean_q, c.content)

            # Semantic score
            sem_score = 0.0
            if q_emb and c.embedding:
                sem_score = cosine_similarity(q_emb, c.embedding)

            scored_chunks.append({
                "chunk": c,
                "lex_score": lex_score,
                "sem_score": sem_score
            })

        # Rank by semantic
        by_sem = sorted(scored_chunks, key=lambda x: x["sem_score"], reverse=True)
        for rank, item in enumerate(by_sem):
            item["rank_sem"] = rank + 1

        # Rank by lexical
        by_lex = sorted(scored_chunks, key=lambda x: x["lex_score"], reverse=True)
        for rank, item in enumerate(by_lex):
            item["rank_lex"] = rank + 1

        # 4. Reciprocal Rank Fusion (RRF)
        # RRF_score = semantic_weight / (60 + rank_sem) + lexical_weight / (60 + rank_lex)
        rrf_results = []
        for item in scored_chunks:
            c = item["chunk"]
            r_sem = item["rank_sem"]
            r_lex = item["rank_lex"]
            rrf_score = (semantic_weight / (60.0 + r_sem)) + (lexical_weight / (60.0 + r_lex))

            rrf_results.append({
                "chunk_id": str(c.id),
                "document_id": str(c.document_id),
                "page_number": c.page_number,
                "chunk_index": c.chunk_index,
                "content": c.content,
                "score": round(rrf_score, 5),
                "semantic_score": round(item["sem_score"], 4),
                "lexical_score": round(item["lex_score"], 4)
            })

        rrf_results.sort(key=lambda x: x["score"], reverse=True)
        return rrf_results[:top_k]


document_rag_service = DocumentRAGService()
