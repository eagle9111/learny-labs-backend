import asyncio
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pymupdf
import pytest

from app.shared.services.cache_service import CacheService
from app.shared.services.document_search_service import get_visual_page_map, find_pages, render_contact_sheets
from app.shared.tools.document_tool import _extract_single_doc


def make_pdf():
    with pymupdf.open() as pdf:
        for i in range(18):
            pdf.new_page().insert_text((30, 40), f'Page {i + 1}: ' + ('Velocity diagram' if i == 9 else 'Introduction'))
        return pdf.tobytes()


@pytest.mark.asyncio
async def test_all_pages_visually_mapped_and_repeated_queries_cached():
    data = make_pdf()
    cache = CacheService()
    responses = [json.dumps({'pages': [{'page': p, 'summary': 'velocity' if p == 10 else 'introduction'}
                                      for p in range(start, start + 6)]}) for start in (1, 7, 13)]
    with patch.object(pymupdf.Page, 'get_text', side_effect=AssertionError('No extraction')), \
         patch.object(cache, '_get_redis', new=AsyncMock(return_value=None)), \
         patch('app.shared.services.document_search_service.cache_service', cache), \
         patch('app.shared.services.document_search_service.vision_service.describe_image', new=AsyncMock(side_effect=responses)) as vision, \
         patch('app.shared.services.document_search_service.llm_service.generate_json_from_prompt', new=AsyncMock(return_value={'pages': [10]})) as rank:
        maps = await asyncio.gather(get_visual_page_map(data), get_visual_page_map(data))
        assert len(maps[0]['pages']) == 18
        assert maps[0] == maps[1]
        assert await find_pages(data, 'explain velocity') == ([10], 18)
        assert await find_pages(data, 'explain velocity') == ([10], 18)
    assert vision.await_count == 3
    assert rank.await_count == 1


@pytest.mark.asyncio
async def test_invalid_partial_map_is_not_cached():
    cache = CacheService()
    with patch.object(cache, '_get_redis', new=AsyncMock(return_value=None)), \
         patch('app.shared.services.document_search_service.cache_service', cache), \
         patch('app.shared.services.document_search_service.render_contact_sheets', return_value=([([1, 2], b'image')], 2)), \
         patch('app.shared.services.document_search_service.vision_service.describe_image', new=AsyncMock(return_value='{"pages":[{"page":1,"summary":"cover"}]}')) as vision:
        for _ in range(2):
            with pytest.raises(RuntimeError, match='omitted'):
                await get_visual_page_map(b'partial')
        assert vision.await_count == 2


@pytest.mark.asyncio
async def test_search_reads_matching_original_page_and_returns_correct_image():
    doc = SimpleNamespace(id=uuid.uuid4(), filename='book.pdf')
    with patch('app.shared.tools.document_tool._load_document_bytes', new=AsyncMock(return_value=b'pdf')), \
         patch('app.shared.services.document_search_service.find_pages', new=AsyncMock(return_value=([10, 11], 18))), \
         patch('app.shared.tools.document_tool.get_cached_page', new=AsyncMock(return_value=None)), \
         patch('app.shared.tools.document_tool.cache_page', new=AsyncMock()), \
         patch('app.shared.tools.document_tool.analyze_pages', new=AsyncMock(side_effect=[('--- PAGE 10 of 18 ---\nVelocity graph', 18), ('--- PAGE 11 of 18 ---\nExample', 18)])) as read:
        content, image = await _extract_single_doc(doc, 'velocity', 1, 3)
        assert image.endswith('/pages/10')
        assert 'Velocity graph' in content
        assert 'Candidate pages: [10, 11]' in content
        assert [(call.args[2], call.args[3]) for call in read.await_args_list] == [(10, 10), (11, 11)]


@pytest.mark.asyncio
async def test_no_match_never_reads_or_displays_first_page():
    doc = SimpleNamespace(id=uuid.uuid4(), filename='book.pdf')
    with patch('app.shared.tools.document_tool._load_document_bytes', new=AsyncMock(return_value=b'pdf')), \
         patch('app.shared.services.document_search_service.find_pages', new=AsyncMock(return_value=([], 18))), \
         patch('app.shared.tools.document_tool.analyze_pages', new=AsyncMock()) as read:
        content, image = await _extract_single_doc(doc, 'unrelated topic', 1, 3)
        assert '[QUERY_NOT_FOUND]' in content
        assert image is None
        read.assert_not_awaited()


def test_contact_sheets_cover_middle_and_end_without_text_extraction():
    with patch.object(pymupdf.Page, 'get_text', side_effect=AssertionError('No extraction')):
        sheets, total = render_contact_sheets(make_pdf())
    assert total == 18
    assert [p for numbers, _ in sheets for p in numbers] == list(range(1, 19))


@pytest.mark.asyncio
async def test_prompt_index_cache_miss_never_runs_cold_indexing():
    from app.shared.services.document_index_service import DocumentIndexService
    service = DocumentIndexService()
    doc = SimpleNamespace(id=uuid.uuid4(), filename='book.pdf', size_bytes=20, file_path='test.pdf')
    with patch('app.shared.services.document_index_service.cache_service.get_problem_index', new=AsyncMock(return_value=None)), \
         patch.object(service, 'index_document', new=AsyncMock()) as cold_index:
        result = await service.get_session_documents_index([doc], cached_only=True)
    assert result['prompt_context'] == ''
    cold_index.assert_not_awaited()
