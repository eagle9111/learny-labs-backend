"""
Unit and Concurrency Tests for Distributed Locking Service.
Validates mutual exclusion, timeout handling, and fallback behavior.
"""

import asyncio
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from app.shared.services.distributed_lock_service import distributed_lock_service


@pytest.mark.asyncio
async def test_distributed_lock_mutual_exclusion_fallback():
    shared_counter = 0
    resource = "test_resource_1"

    async def worker():
        nonlocal shared_counter
        with patch("app.shared.services.cache_service.cache_service._get_redis", new_callable=AsyncMock, return_value=None):
            async with distributed_lock_service.acquire(resource, blocking_timeout=5.0):
                # Critical section
                current = shared_counter
                await asyncio.sleep(0.01)
                shared_counter = current + 1

    # Run 5 concurrent workers competing for the same lock
    await asyncio.gather(*(worker() for _ in range(5)))
    assert shared_counter == 5


@pytest.mark.asyncio
async def test_distributed_lock_blocking_timeout():
    resource = "timeout_test_resource"

    async def long_holder():
        with patch("app.shared.services.cache_service.cache_service._get_redis", new_callable=AsyncMock, return_value=None):
            async with distributed_lock_service.acquire(resource, timeout_seconds=10.0, blocking_timeout=2.0):
                await asyncio.sleep(0.3)

    async def impatient_waiter():
        await asyncio.sleep(0.02)  # ensure holder has acquired
        with patch("app.shared.services.cache_service.cache_service._get_redis", new_callable=AsyncMock, return_value=None):
            with pytest.raises(TimeoutError):
                async with distributed_lock_service.acquire(resource, timeout_seconds=5.0, blocking_timeout=0.05):
                    pass

    await asyncio.gather(long_holder(), impatient_waiter())


@pytest.mark.asyncio
async def test_distributed_lock_with_redis():
    mock_redis = MagicMock()
    mock_r_lock = AsyncMock()
    mock_r_lock.acquire.return_value = True
    mock_r_lock.release.return_value = True
    mock_redis.lock.return_value = mock_r_lock

    with patch("app.shared.services.cache_service.cache_service._get_redis", new_callable=AsyncMock, return_value=mock_redis):
        async with distributed_lock_service.acquire("redis_session_123", timeout_seconds=15.0):
            pass

        mock_redis.lock.assert_called_once_with(
            name="lock:redis_session_123",
            timeout=15.0,
            blocking_timeout=15.0
        )
        mock_r_lock.acquire.assert_called_once()
        mock_r_lock.release.assert_called_once()


@pytest.mark.asyncio
async def test_active_redis_lease_is_renewed_until_work_finishes():
    redis = MagicMock()
    lease = AsyncMock()
    lease.acquire.return_value = True
    redis.lock.return_value = lease
    with patch("app.shared.services.cache_service.cache_service._get_redis", new_callable=AsyncMock, return_value=redis):
        async with distributed_lock_service.acquire("long-agent-task", timeout_seconds=0.06, renew=True):
            await asyncio.sleep(0.08)
            assert lease.extend.await_count >= 2
        renewals = lease.extend.await_count
        await asyncio.sleep(0.03)
        assert lease.extend.await_count == renewals
        lease.release.assert_awaited_once()


@pytest.mark.asyncio
async def test_production_turns_do_not_fall_back_to_unsafe_process_local_locks():
    with patch('app.shared.services.cache_service.cache_service._get_redis', new=AsyncMock(return_value=None)):
        with pytest.raises(RuntimeError, match='coordination'):
            async with distributed_lock_service.acquire('production-session', require_distributed=True):
                pytest.fail('Production work must not run without shared coordination')
