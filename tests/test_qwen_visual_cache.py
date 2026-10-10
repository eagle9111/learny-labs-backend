import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from app.shared.services.gemini_vision_service import GeminiVisionService
from app.shared.services.cache_service import CacheService


@pytest.mark.asyncio
async def test_concurrent_visual_requests_share_one_call_and_reuse_cache():
    service = GeminiVisionService()
    cache = CacheService()
    settings = SimpleNamespace(QWEN_VISION_MODEL='configured-vl', QWEN_API_KEY='test-key', QWEN_BASE_URL='https://example.test/v1', REDIS_URL='')
    client = AsyncMock()
    client.post.return_value = httpx.Response(200, json={'choices': [{'message': {'content': 'Diagram: A connects to B.'}, 'finish_reason': 'stop'}]})
    client.__aenter__.return_value = client
    with patch('app.shared.services.gemini_vision_service.get_settings', return_value=settings), \
         patch('app.shared.services.gemini_vision_service.cache_service', cache), \
         patch.object(cache, '_get_redis', new=AsyncMock(return_value=None)), \
         patch('app.shared.services.gemini_vision_service.httpx.AsyncClient', return_value=client):
        results = await asyncio.gather(service.describe_image(b'image'), service.describe_image(b'image'))
        assert results == ['Diagram: A connects to B.'] * 2
        assert await service.describe_image(b'image') == results[0]
    assert client.post.await_count == 1
    assert client.post.call_args.kwargs['json']['model'] == 'configured-vl'


@pytest.mark.asyncio
async def test_truncated_vision_response_is_not_cached_and_is_retried():
    service = GeminiVisionService()
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.post.return_value = httpx.Response(200, json={'choices': [{'message': {'content': 'partial'}, 'finish_reason': 'length'}]})
    settings = SimpleNamespace(QWEN_VISION_MODEL='configured-vl', QWEN_API_KEY='test-key', QWEN_BASE_URL='https://example.test/v1')
    with patch('app.shared.services.gemini_vision_service.get_settings', return_value=settings), \
         patch('app.shared.services.gemini_vision_service.cache_service.get_vision', new=AsyncMock(return_value=None)), \
         patch('app.shared.services.gemini_vision_service.cache_service.set_vision', new=AsyncMock()) as save, \
         patch('app.shared.services.gemini_vision_service.httpx.AsyncClient', return_value=client):
        assert await service.describe_image(b'image') == ''
        assert await service.describe_image(b'image') == ''
    save.assert_not_awaited()
    assert client.post.await_count == 2


@pytest.mark.asyncio
async def test_failed_primary_uses_another_visual_model_and_caches_success():
    service = GeminiVisionService()
    client = AsyncMock()
    client.__aenter__.return_value = client
    client.post.side_effect = [
        httpx.Response(503),
        httpx.Response(200, json={'choices': [{'message': {'content': 'Graph with slope 2.'}, 'finish_reason': 'stop'}]}),
    ]
    settings = SimpleNamespace(QWEN_VISION_MODEL='primary-vl', QWEN_VISION_FALLBACK_MODELS='fallback-vl',
                               QWEN_API_KEY='test-key', QWEN_BASE_URL='https://example.test/v1')
    with patch('app.shared.services.gemini_vision_service.get_settings', return_value=settings), \
         patch('app.shared.services.gemini_vision_service.cache_service.get_vision', new=AsyncMock(return_value=None)), \
         patch('app.shared.services.gemini_vision_service.cache_service.set_vision', new=AsyncMock()) as save, \
         patch('app.shared.services.gemini_vision_service.httpx.AsyncClient', return_value=client):
        assert await service.describe_image(b'image') == 'Graph with slope 2.'
    assert [call.kwargs['json']['model'] for call in client.post.await_args_list] == ['primary-vl', 'fallback-vl']
    assert all(call.kwargs['json']['messages'][0]['content'][1]['type'] == 'image_url' for call in client.post.await_args_list)
    save.assert_awaited_once()
