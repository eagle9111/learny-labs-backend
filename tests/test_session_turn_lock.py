import pytest
import asyncio
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock, patch
from app.agents.classroom_agent.services.classroom_agent_service import classroom_agent_service


@pytest.mark.asyncio
async def test_overlapping_turn_is_rejected():
    session_id = "test-session-lock-123"

    # Mock distributed_lock_service to simulate lock acquisition failure on second concurrent call
    with patch("app.shared.services.distributed_lock_service.distributed_lock_service.acquire") as mock_acquire:
        # First call acquires lock and simulates slow generator
        # Second call raises TimeoutError
        mock_acquire.side_effect = TimeoutError("Could not acquire lock")

        chunks = []
        async for chunk in classroom_agent_service.generate_classroom_stream_response(
            session_id=session_id,
            prompt="Hello tutor",
            system_instruction="You are a tutor",
            tools=None
        ):
            chunks.append(chunk)

        full_output = "".join(chunks)
        assert '"type": "error"' in full_output
        assert "already generating" in full_output
        assert '"type": "turn_complete"' in full_output


@pytest.mark.asyncio
async def test_rejected_turn_clears_its_active_marker():
    with patch('app.shared.services.distributed_lock_service.distributed_lock_service.acquire', side_effect=TimeoutError('busy')), \
         patch('app.shared.services.cache_service.cache_service.set_active_turn', new_callable=AsyncMock), \
         patch('app.shared.services.cache_service.cache_service.clear_active_turn', new_callable=AsyncMock) as clear:
        chunks = [chunk async for chunk in classroom_agent_service.generate_classroom_stream_response('session', 'question', 'tutor', user_id='user')]
    clear.assert_awaited_once()
    assert clear.call_args.args[0] == 'user'
    assert 'turn_complete' in chunks[-1]


@pytest.mark.asyncio
async def test_slow_agent_work_keeps_transport_alive_without_an_idle_turn():
    @asynccontextmanager
    async def lock(*args, **kwargs):
        yield True
    async def slow_work(**kwargs):
        yield 'data: {"type":"agent_pipeline_log","label":"Reading document..."}\n\n'
        await asyncio.sleep(2.6)
        yield 'data: {"type":"turn_complete"}\n\n'
    with patch('app.shared.services.distributed_lock_service.distributed_lock_service.acquire', lock), patch.object(classroom_agent_service, '_do_generate_stream', slow_work):
        chunks = [chunk async for chunk in classroom_agent_service.generate_classroom_stream_response('session', 'question', 'tutor')]
    assert any('agent_heartbeat' in chunk for chunk in chunks)
    assert not any('idle_ping' in chunk for chunk in chunks)
    assert 'turn_complete' in chunks[-1]


@pytest.mark.asyncio
async def test_agent_setup_failure_is_delivered_as_a_visible_error():
    @asynccontextmanager
    async def lock(*args, **kwargs):
        yield True
    async def broken_work(**kwargs):
        raise RuntimeError('failed context load')
        yield  # Make this an async generator.
    with patch('app.shared.services.distributed_lock_service.distributed_lock_service.acquire', lock), patch.object(classroom_agent_service, '_do_generate_stream', broken_work):
        chunks = [chunk async for chunk in classroom_agent_service.generate_classroom_stream_response('session', 'question', 'tutor')]
    assert any('"type": "error"' in chunk for chunk in chunks)
    assert 'turn_complete' in chunks[-1]


@pytest.mark.asyncio
async def test_rejected_turn_never_force_releases_another_owner_lock():
    with patch('app.shared.services.distributed_lock_service.distributed_lock_service.acquire', side_effect=TimeoutError('busy')), \
         patch('app.shared.services.distributed_lock_service.distributed_lock_service.force_release', new_callable=AsyncMock) as release:
        chunks = [chunk async for chunk in classroom_agent_service.generate_classroom_stream_response('session', 'question', 'tutor')]
    release.assert_not_awaited()
    assert 'turn_complete' in chunks[-1]
