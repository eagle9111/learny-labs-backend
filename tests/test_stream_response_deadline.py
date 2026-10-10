import asyncio
from unittest.mock import patch

import pytest

from app.core.llm.orchestrator import LLMService
from app.core.llm.schemas import ChatMessage, LLMStreamChunk
from app.core.llm.enums import LLMRole


@pytest.mark.asyncio
async def test_empty_frames_cannot_bypass_first_response_deadline():
    closed = []

    class SlowProvider:
        async def stream_chat(self, **kwargs):
            try:
                yield LLMStreamChunk()
                await asyncio.sleep(1)
                yield LLMStreamChunk(text='late')
            finally:
                closed.append(True)

    class FastProvider:
        async def stream_chat(self, **kwargs):
            yield LLMStreamChunk(text='fallback')

    service = LLMService()
    original_wait = asyncio.wait_for

    async def short_wait(awaitable, timeout):
        return await original_wait(awaitable, timeout=min(timeout, 0.01))

    with patch.object(service, '_get_provider_chain', return_value=[('slow', None, SlowProvider()), ('fast', None, FastProvider())]), \
         patch('app.core.llm.orchestrator.asyncio.wait_for', side_effect=short_wait):
        chunks = [chunk async for chunk in service.stream_chat([ChatMessage(role=LLMRole.USER, content='hello')])]
    assert ''.join(chunk.text for chunk in chunks) == 'fallback'
    assert closed == [True]
