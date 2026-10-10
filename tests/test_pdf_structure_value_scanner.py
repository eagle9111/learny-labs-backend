"""Physical pages are now read visually; no native text heuristics or silent skipping."""
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pymupdf
import pytest

from app.shared.services.document_visual_service import analyze_pages, render_pages
from app.shared.tools.document_tool import _extract_single_doc


def make_pdf():
    with pymupdf.open() as pdf:
        pdf.new_page()
        page = pdf.new_page()
        page.insert_text((30, 40), 'Question 2: v = 7 m/s')
        return pdf.tobytes()


def test_visual_render_preserves_requested_page_and_never_extracts_text():
    with patch.object(pymupdf.Page, 'get_text', side_effect=AssertionError('Text extraction forbidden')):
        pages, total = render_pages(make_pdf(), 'physics.pdf', 2, 3)
    assert total == 2
    assert [page[0] for page in pages] == [2]
    assert pages[0][1].startswith(b'\x89PNG')
    with pytest.raises(ValueError, match='contains 2 pages'):
        render_pages(make_pdf(), 'physics.pdf', 3, 4)


@pytest.mark.asyncio
async def test_every_pdf_page_goes_through_vision_and_keeps_page_markers():
    with patch('app.shared.services.document_visual_service.vision_service.describe_image',
               new=AsyncMock(side_effect=['Blank physical page.', 'Question 2: v = 7 m/s; arrow points right.'])) as vision:
        content, total = await analyze_pages(make_pdf(), 'physics.pdf', 1, 2)
    assert vision.await_count == 2
    assert total == 2
    assert 'PAGE 2 of 2' in content
    assert 'arrow points right' in content


@pytest.mark.asyncio
async def test_failed_vision_does_not_fall_back_or_claim_success():
    with patch('app.shared.services.document_visual_service.vision_service.describe_image', new=AsyncMock(return_value='')):
        with pytest.raises(RuntimeError, match='VISION_UNAVAILABLE'):
            await analyze_pages(make_pdf(), 'physics.pdf', 2, 2)


@pytest.mark.asyncio
async def test_read_returns_exact_visual_page_and_marks_search_scope():
    doc = SimpleNamespace(id=uuid.uuid4(), filename='physics.pdf', size_bytes=1024, file_path='test.pdf')
    with patch('app.shared.tools.document_tool._load_document_bytes', new=AsyncMock(return_value=make_pdf())), \
         patch('app.shared.services.document_visual_service.vision_service.describe_image', new=AsyncMock(return_value='Question 2: v = 7 m/s')), \
         patch('app.shared.tools.document_tool.get_cached_page', new=AsyncMock(return_value=None)), \
         patch('app.shared.tools.document_tool.cache_page', new=AsyncMock()):
        content, image = await _extract_single_doc(doc, 'velocity', 2, 2, raw_start=2)
    assert image.endswith('/pages/2')
    assert 'Question 2: v = 7 m/s' in content
    assert 'Only pages 2-2' in content
