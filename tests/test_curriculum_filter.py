import pytest
from unittest.mock import AsyncMock, MagicMock
from sqlalchemy import JSON
from app.models.document_chunk import DocumentChunk
from app.models.project import CurriculumOption
from app.shared.services.country_service import is_blocked_curriculum, BLOCKED_CURRICULUM_CODES


def test_document_chunk_embedding_is_json():
    """Verify DocumentChunk.embedding is permanently Column(JSON, nullable=True)."""
    col = DocumentChunk.__table__.columns["embedding"]
    assert isinstance(col.type, JSON)
    assert col.nullable is True


def test_is_blocked_curriculum_blocks_israel():
    """Verify that Israel and country codes il/isr are blocked."""
    assert is_blocked_curriculum("il", "Israel") is True
    assert is_blocked_curriculum("IL", "State of Israel") is True
    assert is_blocked_curriculum("isr", "Israel") is True
    assert is_blocked_curriculum("IL", "Palestine") is True
    assert is_blocked_curriculum("ps", "Israel") is True
    assert is_blocked_curriculum("xy", "israel (occupied)") is True


def test_is_blocked_curriculum_allows_other_countries():
    """Verify that standard countries are permitted."""
    assert is_blocked_curriculum("us", "United States") is False
    assert is_blocked_curriculum("gb", "United Kingdom") is False
    assert is_blocked_curriculum("eg", "Egypt") is False
    assert is_blocked_curriculum("lb", "Lebanon") is False
    assert is_blocked_curriculum("fr", "France") is False


@pytest.mark.asyncio
async def test_country_service_filters_israel_from_options():
    """Verify get_db_curriculum_options excludes Israel."""
    from app.shared.services.country_service import get_db_curriculum_options

    mock_db = AsyncMock()
    mock_opt1 = CurriculumOption(code="us", name="United States", label="United States", is_priority=False)
    mock_opt2 = CurriculumOption(code="il", name="Israel", label="Israel", is_priority=False)
    mock_opt3 = CurriculumOption(code="eg", name="Egypt", label="Egypt", is_priority=False)

    mock_scalars = MagicMock()
    mock_scalars.all.return_value = [mock_opt1, mock_opt2, mock_opt3]
    mock_result = MagicMock()
    mock_result.scalars.return_value = mock_scalars
    mock_db.execute.return_value = mock_result

    results = await get_db_curriculum_options(mock_db)

    labels = [r.label for r in results]
    codes = [r.code for r in results]

    assert "Israel" not in labels
    assert "il" not in codes
    assert "United States" in labels
    assert "Egypt" in labels
