"""
Distributed Locking Service
Provides cluster-safe distributed locks via Redis for multi-worker deployment,
with graceful fallback to process-level asyncio.Lock when Redis is unavailable.
"""

import asyncio
import logging
from contextlib import suppress
from contextlib import asynccontextmanager
from typing import Dict, AsyncGenerator
from app.shared.services.cache_service import cache_service

logger = logging.getLogger(__name__)


class DistributedLockService:
    def __init__(self):
        self._fallback_locks: Dict[str, asyncio.Lock] = {}
        self._local_lock = asyncio.Lock()

    async def _get_fallback_lock(self, key: str) -> asyncio.Lock:
        async with self._local_lock:
            if key not in self._fallback_locks:
                self._fallback_locks[key] = asyncio.Lock()
            # Bounded cache cleanup if too many keys accumulate
            if len(self._fallback_locks) > 2000:
                # prune keys that are not currently locked
                unlocked = [k for k, l in self._fallback_locks.items() if not l.locked()]
                for k in unlocked[:1000]:
                    del self._fallback_locks[k]
            return self._fallback_locks[key]

    @asynccontextmanager
    async def acquire(
        self,
        resource_key: str,
        timeout_seconds: float = 30.0,
        blocking_timeout: float = 15.0,
        renew: bool = False,
        require_distributed: bool = False,
    ) -> AsyncGenerator[bool, None]:
        """
        Acquires a distributed lock. Prefers Redis for cross-worker cluster safety.
        Falls back to local asyncio.Lock if Redis is offline.
        """
        lock_name = f"lock:{resource_key}"
        redis_client = None

        try:
            redis_client = await cache_service._get_redis()
        except Exception as e:
            logger.debug(f"[DistributedLock] Redis check exception: {e}")
            redis_client = None

        if redis_client is not None:
            # 1. Redis Distributed Lock
            r_lock = redis_client.lock(
                name=lock_name,
                timeout=timeout_seconds,
                blocking_timeout=blocking_timeout
            )
            acquired = False
            use_fallback = False
            try:
                acquired = await r_lock.acquire()
                if not acquired:
                    raise TimeoutError(f"Could not acquire distributed lock for {resource_key} within {blocking_timeout}s")
            except TimeoutError:
                raise
            except Exception as e:
                logger.warning(f"[DistributedLock] Redis acquire error: {e}. Falling back to local lock.")
                use_fallback = True

            if not use_fallback:
                owner = asyncio.current_task()
                async def renew_lease():
                    try:
                        while True:
                            await asyncio.sleep(timeout_seconds / 3)
                            await r_lock.extend(timeout_seconds, replace_ttl=True)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        logger.error('[DistributedLock] Active lease lost; stopping its work.')
                        if owner:
                            owner.cancel()
                renewal = asyncio.create_task(renew_lease()) if renew else None
                try:
                    yield True
                finally:
                    if renewal:
                        renewal.cancel()
                        with suppress(asyncio.CancelledError):
                            await renewal
                    if acquired:
                        try:
                            await asyncio.shield(r_lock.release())
                        except (asyncio.CancelledError, Exception) as rel_err:
                            logger.debug(f"[DistributedLock] Error releasing Redis lock: {rel_err}")
                return

        if require_distributed:
            raise RuntimeError("Shared classroom coordination is unavailable")

        # 2. Local Fallback Lock
        f_lock = await self._get_fallback_lock(resource_key)
        try:
            await asyncio.wait_for(f_lock.acquire(), timeout=blocking_timeout)
            try:
                yield True
            finally:
                f_lock.release()
        except asyncio.TimeoutError:
            raise TimeoutError(f"Could not acquire fallback lock for {resource_key} within {blocking_timeout}s")

    async def force_release(self, resource_key: str) -> None:
        """
        Forcefully releases the distributed lock for resource_key from Redis
        and local fallback locks. Used during turn takeovers/supersessions.
        """
        lock_name = f"lock:{resource_key}"
        try:
            redis_client = await cache_service._get_redis()
            if redis_client is not None:
                await redis_client.delete(lock_name)
        except Exception as e:
            logger.debug(f"[DistributedLock] force_release Redis delete error: {e}")

        async with self._local_lock:
            f_lock = self._fallback_locks.get(resource_key)
            if f_lock and f_lock.locked():
                try:
                    f_lock.release()
                except RuntimeError:
                    pass


distributed_lock_service = DistributedLockService()

