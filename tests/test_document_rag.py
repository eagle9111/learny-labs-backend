"""
Unit and Integration Tests for Document RAG Service and Hybrid Search Pipeline.
Validates chunking, cosine similarity, lexical scoring, and Reciprocal Rank Fusion (RRF).
"""

import uuid
import pytest
from unittest.mock import AsyncMock, patch, MagicMock

from app.shared.services.document_rag_service import (
    chunk_text,
    compute_lexical_score,
    cosine_similarity,
    document_rag_service,
)
from app.models.document_chunk import DocumentChunk
from app.shared.tools import document_tool


def test_chunk_text_windowing():
    # Short text
    short_text = "This is a single short sentence."
    chunks = chunk_text(short_text, chunk_size=50, overlap=10)
    assert len(chunks) == 1
    assert chunks[0] == short_text

    # Long text with multiple words
    words = [f"word_{i}" for i in range(120)]
    long_text = " ".join(words)
    chunks = chunk_text(long_text, chunk_size=50, overlap=10)
    assert len(chunks) >= 3
    # Check overlap: end of chunk 0 should overlap start of chunk 1
    assert "word_45" in chunks[0]
    assert "word_45" in chunks[1]


def test_cosine_similarity_edge_cases():
    v1 = [1.0, 0.0, 0.0]
    v2 = [1.0, 0.0, 0.0]
    assert round(cosine_similarity(v1, v2), 4) == 1.0

    v_orth = [0.0, 1.0, 0.0]
    assert round(cosine_similarity(v1, v_orth), 4) == 0.0

    v_opp = [-1.0, 0.0, 0.0]
    assert round(cosine_similarity(v1, v_opp), 4) == -1.0

    # Zero vector handling
    assert cosine_similarity([], v1) == 0.0
    assert cosine_similarity([0.0, 0.0], [0.0, 0.0]) == 0.0


def test_compute_lexical_score():
    query = "gravitational force mass"
    doc_match = "Newton defined the gravitational force as proportional to mass."
    score_match = compute_lexical_score(query, doc_match)
    assert score_match > 0.5

    doc_irrelevant = "The cellular membrane controls the transport of glucose."
    score_irrelevant = compute_lexical_score(query, doc_irrelevant)
    assert score_irrelevant == 0.0


@pytest.mark.asyncio
async def test_hybrid_search_rrf_ranking():
    doc_id = uuid.uuid4()
    mock_db = AsyncMock()

    chunk1 = DocumentChunk(
        id=uuid.uuid4(),
        document_id=doc_id,
        chunk_index=0,
        page_number=1,
        content="Calculus derivatives and the chain rule for trigonometric functions.",
        embedding=[0.9, 0.1, 0.0]
    )
    chunk2 = DocumentChunk(
        id=uuid.uuid4(),
        document_id=doc_id,
        chunk_index=1,
        page_number=2,
        content="History of Renaissance art in Florence and Rome.",
        embedding=[0.0, 0.0, 0.9]
    )

    mock_res = MagicMock()
    mock_res.scalars.return_value.all.return_value = [chunk1, chunk2]
    mock_db.execute.return_value = mock_res

    # Mock query embedding aligned with chunk1
    with patch.object(document_rag_service, "generate_embedding", new_callable=AsyncMock) as m_emb:
        m_emb.return_value = [0.95, 0.05, 0.0]

        results = await document_rag_service.hybrid_search(
            mock_db,
            doc_id,
            query="chain rule derivatives",
            top_k=2
        )

        assert len(results) == 2
        # Chunk 1 must rank highest due to both high semantic similarity and lexical match
        assert results[0]["chunk_id"] == str(chunk1.id)
        assert results[0]["page_number"] == 1
        assert results[0]["score"] > results[1]["score"]
        assert results[0]["lexical_score"] > results[1]["lexical_score"]


@pytest.mark.asyncio
async def test_document_tool_uses_visual_pages_instead_of_legacy_rag():
    doc_id = uuid.uuid4()
    sess_id = str(uuid.uuid4())

    mock_doc = MagicMock()
    mock_doc.id = doc_id
    mock_doc.filename = "Physics_Calculus.pdf"

    mock_session = MagicMock()
    mock_session.project_id = uuid.uuid4()
    mock_session.user_id = uuid.uuid4()

    mock_db = AsyncMock()

    # Session query result
    m_sess_res = MagicMock()
    m_sess_res.scalars.return_value.first.return_value = mock_session

    # Project documents result
    m_docs_res = MagicMock()
    m_docs_res.scalars.return_value.all.return_value = [mock_doc]

    # Project query result
    m_proj_res = MagicMock()
    m_proj_res.scalars.return_value.first.return_value = MagicMock(subject="Physics", name="Calculus Unit")

    mock_db.execute.side_effect = [m_sess_res, m_docs_res, m_proj_res]

    mock_rag_matches = [
        {
            "chunk_id": str(uuid.uuid4()),
            "document_id": str(doc_id),
            "page_number": 3,
            "chunk_index": 0,
            "content": "Velocity is the first time derivative of displacement: v(t) = ds/dt.",
            "score": 0.032,
            "semantic_score": 0.88,
            "lexical_score": 0.75
        }
    ]

    with patch("app.shared.services.document_progress_service.document_progress_service.get_active_document_and_page", new_callable=AsyncMock, return_value=(mock_doc, 1)), \
         patch("app.shared.services.document_progress_service.document_progress_service.record_active_document_page", new_callable=AsyncMock), \
         patch("app.shared.services.document_rag_service.document_rag_service.hybrid_search", new_callable=AsyncMock, return_value=mock_rag_matches) as legacy_search, \
         patch("app.shared.tools.document_tool._extract_single_doc", new=AsyncMock(return_value=("--- PAGE 1 ---\nQwen visual observations: velocity diagram.", f"/api/v1/documents/{doc_id}/pages/1"))) as visual_read:

        fn_args = {
            "query": "velocity time derivative",
            "filename": "Physics_Calculus.pdf"
        }
        res, msgs = await document_tool.execute(fn_args, mock_db, sess_id)

        assert res["status"] == "success"
        assert "Qwen visual observations" in res["content"]
        assert res["image_url"] == f"/api/v1/documents/{doc_id}/pages/1"
        legacy_search.assert_not_awaited()
        visual_read.assert_awaited_once()
