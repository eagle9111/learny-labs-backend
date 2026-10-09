import math
import logging
from typing import List, Dict, Any, Optional, cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.core.llm_client import get_llm_client
from app.core.config import get_settings
from app.models.curriculum_rag import CurriculumDocument

logger = logging.getLogger(__name__)
settings = get_settings()

def cosine_similarity(vec1: List[float], vec2: List[float]) -> float:
    if not vec1 or not vec2 or len(vec1) != len(vec2):
        return 0.0
    dot_product = sum(a * b for a, b in zip(vec1, vec2))
    magnitude1 = math.sqrt(sum(a * a for a in vec1))
    magnitude2 = math.sqrt(sum(b * b for b in vec2))
    if magnitude1 == 0 or magnitude2 == 0:
        return 0.0
    return dot_product / (magnitude1 * magnitude2)

class CurriculumRAGService:
    """
    Production-grade Curriculum RAG Service.
    Retrieves country-specific syllabus objectives, command words, mark schemes, 
    and authentic pedagogical rubrics.
    """

    def __init__(self):
        self.client = get_llm_client()
        self.embedding_model = "gemini-embedding-001"

    async def generate_embedding(self, text: str) -> Optional[List[float]]:
        if not text or not text.strip():
            return None
        try:
            # Using Google GenAI embedding API
            response = await self.client.aio.models.embed_content(
                model=self.embedding_model,
                contents=text[:2000]
            )
            if response.embeddings and len(response.embeddings) > 0:
                values = response.embeddings[0].values
                if values is not None:
                    return list(values)
            return None
        except Exception as e:
            logger.warning(f"Failed to generate embedding via {self.embedding_model}: {e}")
            return None

    async def search_curriculum_standards(
        self,
        db: AsyncSession,
        query_text: str,
        subject: Optional[str] = None,
        grade_level: Optional[str] = None,
        curriculum: Optional[str] = None,
        country: Optional[str] = None,
        top_k: int = 5
    ) -> List[Dict[str, Any]]:
        """
        Hybrid retrieval: Filter by subject/curriculum/grade in SQL, 
        then rank by vector cosine similarity.
        """
        stmt = select(CurriculumDocument)
        filters = []

        if subject and subject.strip():
            filters.append(CurriculumDocument.subject.ilike(f"%{subject.strip()}%"))
        if curriculum and curriculum.strip():
            filters.append(CurriculumDocument.curriculum.ilike(f"%{curriculum.strip()}%"))
        if country and country.strip():
            if "israel" in country.strip().lower():
                return []
            filters.append(CurriculumDocument.country.ilike(f"%{country.strip()}%"))

        # Base safety: exclude any documents tagged with Israel
        filters.append(~CurriculumDocument.country.ilike("%israel%"))

        if filters:
            stmt = stmt.filter(*filters)

        result = await db.execute(stmt)
        docs = list(result.scalars().all())

        if not docs:
            # Fallback: search without strict subject filters
            fallback_stmt = select(CurriculumDocument).filter(~CurriculumDocument.country.ilike("%israel%")).limit(50)
            fallback_res = await db.execute(fallback_stmt)
            docs = list(fallback_res.scalars().all())

        if not docs:
            return []

        # Generate embedding for the search query
        query_vec = await self.generate_embedding(query_text)

        scored_docs = []
        for doc in docs:
            score = 0.5  # default neutral score
            doc_embedding = cast(Optional[List[float]], doc.embedding)
            if query_vec and doc_embedding:
                score = cosine_similarity(query_vec, doc_embedding)
            
            scored_docs.append({
                "id": str(doc.id),
                "subject": doc.subject,
                "grade_level": doc.grade_level,
                "curriculum": doc.curriculum,
                "country": doc.country,
                "topic": doc.topic,
                "content": doc.content,
                "metadata": doc.metadata_json,
                "similarity_score": score
            })

        # Sort descending by similarity score
        scored_docs.sort(key=lambda x: x["similarity_score"], reverse=True)
        return scored_docs[:top_k]

    async def ingest_document(
        self,
        db: AsyncSession,
        subject: str,
        content: str,
        grade_level: Optional[str] = None,
        curriculum: Optional[str] = None,
        country: Optional[str] = None,
        topic: Optional[str] = None,
        metadata_json: Optional[Dict[str, Any]] = None
    ) -> CurriculumDocument:
        """
        Embeds and stores a curriculum standard, syllabus chunk, or mark scheme.
        """
        vec = await self.generate_embedding(content)
        doc = CurriculumDocument(
            subject=subject,
            content=content,
            grade_level=grade_level,
            curriculum=curriculum,
            country=country,
            topic=topic,
            metadata_json=metadata_json,
            embedding=vec
        )
        db.add(doc)
        await db.commit()
        await db.refresh(doc)
        return doc

curriculum_rag_service = CurriculumRAGService()
