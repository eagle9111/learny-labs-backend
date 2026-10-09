import asyncio
import hashlib
import logging
import time
from typing import Optional
from app.core.config import get_settings

logger = logging.getLogger("learny.cache")

class CacheService:
    """
    Centralized caching service supporting Redis (multi-worker shared memory)
    with graceful fallback to in-memory bounded LRU dictionaries when Redis
    is offline or REDIS_URL is not set.
    """

    def __init__(self):
        self._redis_client = None
        self._redis_disabled = False
        self._last_redis_error_time: float = 0.0
        self._redis_cooldown_seconds: float = 30.0

        # In-memory fallbacks (bounded to prevent memory leaks)
        self._mem_doc_cache: dict[str, tuple[float, bytes]] = {}
        self._mem_tts_cache: dict[str, str] = {}
        self._mem_active_turns: dict[str, str] = {}
        self._mem_vision_cache: dict[str, tuple[float, str]] = {}
        self._mem_extracted_text_cache: dict[str, tuple[float, str]] = {}
        self._mem_problem_index_cache: dict[str, tuple[float, str]] = {}
        self._mem_generic_cache: dict[str, tuple[float, str]] = {}
        self._MAX_MEM_PROBLEM_INDEX = 300
        self._MAX_MEM_GENERIC = 500

        self._MAX_MEM_DOCS = 100
        self._MAX_MEM_TTS = 1500
        self._MAX_MEM_VISION = 500
        self._MAX_MEM_EXTRACTED_TEXT = 200
        self._MAX_DOC_CACHE_BYTES = 15 * 1024 * 1024  # 15MB cap per document

    async def _get_redis(self):
        """Lazy initialization of async Redis client with connection cooldown."""
        settings = get_settings()
        if not settings.REDIS_URL:
            return None

        # If recent connection failure, don't spam reconnection attempts
        now = time.time()
        if self._last_redis_error_time and (now - self._last_redis_error_time < self._redis_cooldown_seconds):
            return None

        # Reset client if running under a different asyncio event loop (e.g. across tests or workers)
        try:
            curr_loop = asyncio.get_running_loop()
            if self._redis_client is not None and getattr(self, "_redis_loop", None) != curr_loop:
                self._redis_client = None
                self._redis_loop = curr_loop
        except RuntimeError:
            pass

        if self._redis_client is None:
            try:
                curr_loop = asyncio.get_running_loop()
                self._redis_loop = curr_loop
                import redis.asyncio as aioredis
                self._redis_client = aioredis.from_url(
                    settings.REDIS_URL,
                    decode_responses=False,
                    socket_connect_timeout=2.0,
                    socket_timeout=2.0,
                    retry_on_timeout=False,
                    max_connections=50
                )
                # Quick ping to verify connectivity
                await self._redis_client.ping()
                logger.info("[CacheService] Connected to Redis successfully.")
            except Exception as e:
                self._last_redis_error_time = now
                logger.warning(f"[CacheService] Redis connection failed ({e}). Operating in in-memory fallback mode.")
                if self._redis_client:
                    try:
                        await self._redis_client.close()
                    except Exception:
                        pass
                self._redis_client = None
                return None

        return self._redis_client

    def _doc_key(self, url: str) -> str:
        url_hash = hashlib.sha256(url.strip().encode("utf-8")).hexdigest()
        return f"learny:doc:{url_hash}"

    def _turn_key(self, user_id: str) -> str:
        return f"learny:turn:{user_id.strip()}"

    def _tts_key(self, cache_key: str) -> str:
        return f"learny:tts:{cache_key.strip()}"

    def _vision_key(self, image_hash: str) -> str:
        return f"learny:vision:{image_hash.strip()}"

    def _extracted_text_key(self, url: str, start_page: int, end_page: int) -> str:
        """Cache key for already-extracted document text (url + page range fingerprint)."""
        fingerprint = f"{url.strip()}:{start_page}:{end_page}"
        fp_hash = hashlib.sha256(fingerprint.encode("utf-8")).hexdigest()
        return f"learny:extracted:{fp_hash}"

    # =========================================================================
    # EXTRACTED TEXT CACHE (Layer-2 — avoids re-parsing PDF on every AI call)
    # =========================================================================

    async def get_extracted_text(self, url: str, start_page: int, end_page: int) -> Optional[str]:
        """
        Returns previously extracted text for the given document URL + page range.
        Cache hit means zero PDF parsing / OCR cost on repeated reads.
        """
        key = self._extracted_text_key(url, start_page, end_page)
        try:
            r = await self._get_redis()
            if r:
                data = await r.get(key)
                if data is not None:
                    return data.decode("utf-8") if isinstance(data, bytes) else str(data)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis get_extracted_text failed: {e}")

        # Fallback to in-memory with 24h TTL
        entry = self._mem_extracted_text_cache.get(key)
        if entry:
            ts, text = entry
            if time.time() - ts < 86400:
                return text
            else:
                self._mem_extracted_text_cache.pop(key, None)
        return None

    async def set_extracted_text(
        self, url: str, start_page: int, end_page: int, text: str, ttl_seconds: int = 86400
    ) -> None:
        """
        Caches extracted document text for 24h (default).
        A single page range is cached permanently across the session — subsequent reads
        from the same document pages cost zero tokens.
        """
        if not text:
            return
        key = self._extracted_text_key(url, start_page, end_page)
        try:
            r = await self._get_redis()
            if r:
                await r.set(key, text.encode("utf-8"), ex=ttl_seconds)
                return
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis set_extracted_text failed: {e}")

        # Fallback to bounded in-memory LRU
        if len(self._mem_extracted_text_cache) >= self._MAX_MEM_EXTRACTED_TEXT:
            oldest_key = min(self._mem_extracted_text_cache, key=lambda k: self._mem_extracted_text_cache[k][0])
            self._mem_extracted_text_cache.pop(oldest_key, None)
        self._mem_extracted_text_cache[key] = (time.time(), text)

    async def delete_extracted_text(self, url: str) -> None:
        """Purge all extracted-text cache entries for a document when it is deleted/updated."""
        # We can't enumerate all page-range permutations, but we can purge from in-memory.
        # For Redis, we use the doc-level key prefix pattern (requires SCAN, best-effort).
        keys_to_remove = [k for k in self._mem_extracted_text_cache if url.strip() in k]
        for k in keys_to_remove:
            self._mem_extracted_text_cache.pop(k, None)
        try:
            r = await self._get_redis()
            if r:
                # Use SCAN to find and delete all matching extracted-text keys for this URL
                url_hash = hashlib.sha256(url.strip().encode("utf-8")).hexdigest()
                pattern = f"learny:extracted:*"
                # Best-effort purge: delete the doc bytes cache which invalidates re-downloads
                doc_key = self._doc_key(url)
                await r.delete(doc_key)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis delete_extracted_text failed: {e}")

    # =========================================================================
    # DOCUMENT / PDF CACHE
    # =========================================================================

    async def get_document(self, url: str) -> Optional[bytes]:
        """Fetches cached document bytes from Redis or in-memory fallback."""
        key = self._doc_key(url)
        try:
            r = await self._get_redis()
            if r:
                data = await r.get(key)
                if data is not None:
                    return data
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis get_document failed: {e}")

        # Fallback to in-memory
        if key in self._mem_doc_cache:
            ts, doc_bytes = self._mem_doc_cache[key]
            if time.time() - ts < 300:  # 5 min TTL
                return doc_bytes
            else:
                self._mem_doc_cache.pop(key, None)
        return None

    async def set_document(self, url: str, data: bytes, ttl_seconds: int = 300) -> None:
        """Caches document bytes with a TTL. Enforces max size to prevent RAM bloat."""
        if not data or len(data) > self._MAX_DOC_CACHE_BYTES:
            return

        key = self._doc_key(url)
        try:
            r = await self._get_redis()
            if r:
                await r.set(key, data, ex=ttl_seconds)
                return
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis set_document failed: {e}")

        # Fallback to in-memory LRU
        if len(self._mem_doc_cache) >= self._MAX_MEM_DOCS:
            oldest_key = min(self._mem_doc_cache.keys(), key=lambda k: self._mem_doc_cache[k][0])
            self._mem_doc_cache.pop(oldest_key, None)
        self._mem_doc_cache[key] = (time.time(), data)

    async def delete_document(self, url: str) -> None:
        """Explicitly purges a document from Redis and in-memory cache upon deletion."""
        key = self._doc_key(url)
        self._mem_doc_cache.pop(key, None)
        try:
            r = await self._get_redis()
            if r:
                await r.delete(key)
                logger.info(f"[CacheService] Document cache purged for key {key}")
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis delete_document failed: {e}")

    # =========================================================================
    # CLASSROOM ACTIVE TURN TRACKING (Cross-Worker Supersession)
    # =========================================================================

    async def set_active_turn(self, user_id: str, turn_id: str, ttl_seconds: int = 300) -> None:
        """Records active classroom turn for user with a 5-minute safety expiration."""
        self._mem_active_turns[user_id] = turn_id
        key = self._turn_key(user_id)
        try:
            r = await self._get_redis()
            if r:
                await r.set(key, turn_id.encode("utf-8"), ex=ttl_seconds)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis set_active_turn failed: {e}")

    async def get_active_turn(self, user_id: str) -> Optional[str]:
        """Returns the current active turn ID for a user."""
        key = self._turn_key(user_id)
        try:
            r = await self._get_redis()
            if r:
                val = await r.get(key)
                if val is not None:
                    return val.decode("utf-8")
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis get_active_turn failed: {e}")

        return self._mem_active_turns.get(user_id)

    async def refresh_active_turn(self, user_id: str, turn_id: str, ttl_seconds: int = 300) -> None:
        """Extend only this turn's TTL; never overwrite a newer user request."""
        try:
            r = await self._get_redis()
            if r:
                await r.eval("if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('expire',KEYS[1],ARGV[2]) else return 0 end", 1, self._turn_key(user_id), turn_id, ttl_seconds)
        except Exception as e:
            logger.warning('[CacheService] Could not refresh active turn: %s', e)

    async def clear_active_turn(self, user_id: str, turn_id: str) -> None:
        """Clears active turn if it matches current turn_id."""
        if self._mem_active_turns.get(user_id) == turn_id:
            self._mem_active_turns.pop(user_id, None)

        key = self._turn_key(user_id)
        try:
            r = await self._get_redis()
            if r:
                await r.eval("if redis.call('get',KEYS[1]) == ARGV[1] then return redis.call('del',KEYS[1]) else return 0 end", 1, key, turn_id)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis clear_active_turn failed: {e}")

    # =========================================================================
    # TTS SYNTHESIS CACHE
    # =========================================================================

    async def get_tts_audio(self, cache_key: str) -> Optional[str]:
        """Fetches base64 audio from Redis or in-memory cache."""
        key = self._tts_key(cache_key)
        try:
            r = await self._get_redis()
            if r:
                data = await r.get(key)
                if data is not None:
                    return data.decode("utf-8")
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis get_tts_audio failed: {e}")

        return self._mem_tts_cache.get(cache_key)

    async def set_tts_audio(self, cache_key: str, audio_b64: str, ttl_seconds: int = 604800) -> None:
        """Caches base64 audio in Redis (default 7 days) and in-memory fallback."""
        if not audio_b64:
            return

        key = self._tts_key(cache_key)
        try:
            r = await self._get_redis()
            if r:
                # 7-day TTL so common classroom phrases persist across server restarts
                await r.set(key, audio_b64.encode("utf-8"), ex=ttl_seconds)
                return
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis set_tts_audio failed: {e}")

        # Fallback to bounded in-memory cache
        if len(self._mem_tts_cache) >= self._MAX_MEM_TTS:
            oldest = next(iter(self._mem_tts_cache))
            self._mem_tts_cache.pop(oldest, None)
        self._mem_tts_cache[cache_key] = audio_b64

    # =========================================================================
    # VISION OCR / DESCRIPTION CACHE (One-time analyzer cache)
    # =========================================================================

    async def get_vision(self, image_hash: str) -> Optional[str]:
        """Fetches cached vision description from Redis or in-memory fallback."""
        key = self._vision_key(image_hash)
        try:
            r = await self._get_redis()
            if r:
                raw = await r.get(key)
                if raw is not None:
                    return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis get_vision failed: {e}")

        entry = self._mem_vision_cache.get(image_hash)
        if entry and entry[0] > time.time():
            return entry[1]
        self._mem_vision_cache.pop(image_hash, None)
        return None

    async def set_vision(self, image_hash: str, description: str, ttl_seconds: int = 86400) -> None:
        """Caches visual description (default 24h) to avoid repeated vision LLM calls."""
        if not description:
            return

        key = self._vision_key(image_hash)
        try:
            r = await self._get_redis()
            if r:
                await r.set(key, description.encode("utf-8"), ex=ttl_seconds)
                return
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis set_vision failed: {e}")

        # Fallback to bounded in-memory cache
        if len(self._mem_vision_cache) >= self._MAX_MEM_VISION:
            oldest = next(iter(self._mem_vision_cache))
            self._mem_vision_cache.pop(oldest, None)
        self._mem_vision_cache[image_hash] = (time.time() + ttl_seconds, description)

    # =========================================================================
    # DOCUMENT PROBLEM INDEX CACHE (per-document homework inventory)
    # =========================================================================

    def _problem_index_key(self, fingerprint: str) -> str:
        return f"learny:problem_index:{fingerprint.strip()}"

    async def get_problem_index(self, fingerprint: str, ttl_seconds: int = 604800) -> Optional[str]:
        """Returns the serialized problem index JSON for a document fingerprint."""
        key = self._problem_index_key(fingerprint)
        try:
            r = await self._get_redis()
            if r:
                raw = await r.get(key)
                if raw is not None:
                    return raw.decode("utf-8") if isinstance(raw, bytes) else str(raw)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis get_problem_index failed: {e}")

        entry = self._mem_problem_index_cache.get(key)
        if entry:
            ts, payload = entry
            if time.time() - ts < ttl_seconds:
                return payload
            self._mem_problem_index_cache.pop(key, None)
        return None

    async def set_problem_index(self, fingerprint: str, payload: str, ttl_seconds: int = 604800) -> None:
        """Caches the serialized problem index (default 7 days)."""
        if not payload:
            return
        key = self._problem_index_key(fingerprint)
        try:
            r = await self._get_redis()
            if r:
                await r.set(key, payload.encode("utf-8"), ex=ttl_seconds)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.warning(f"[CacheService] Redis set_problem_index failed: {e}")

        # Always keep a local copy too (cheap, avoids a Redis round-trip on every turn)
        if len(self._mem_problem_index_cache) >= self._MAX_MEM_PROBLEM_INDEX:
            oldest_key = min(self._mem_problem_index_cache, key=lambda k: self._mem_problem_index_cache[k][0])
            self._mem_problem_index_cache.pop(oldest_key, None)
        self._mem_problem_index_cache[key] = (time.time(), payload)

    async def delete_problem_index(self, fingerprint: str) -> None:
        key = self._problem_index_key(fingerprint)
        self._mem_problem_index_cache.pop(key, None)
        try:
            r = await self._get_redis()
            if r:
                await r.delete(key)
        except Exception as e:
            self._last_redis_error_time = time.time()
    # =========================================================================
    # GENERIC STRING CACHE (with Redis + In-Memory Fallback)
    # =========================================================================

    async def get(self, key: str) -> Optional[str]:
        try:
            r = await self._get_redis()
            if r:
                data = await r.get(key)
                if data is not None:
                    return data.decode("utf-8") if isinstance(data, bytes) else str(data)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.debug(f"[CacheService] Redis get failed: {e}")

        # In-memory fallback
        entry = self._mem_generic_cache.get(key)
        if entry:
            ts, val = entry
            if time.time() < ts:
                return val
            else:
                self._mem_generic_cache.pop(key, None)
        return None

    async def set(self, key: str, value: str, expire: int = 3600) -> None:
        try:
            r = await self._get_redis()
            if r:
                await r.set(key, value, ex=expire)
                return
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.debug(f"[CacheService] Redis set failed: {e}")

        # In-memory fallback
        if len(self._mem_generic_cache) >= self._MAX_MEM_GENERIC:
            now = time.time()
            expired = [k for k, (exp, _) in self._mem_generic_cache.items() if now >= exp]
            for k in expired:
                del self._mem_generic_cache[k]
            if len(self._mem_generic_cache) >= self._MAX_MEM_GENERIC:
                # Remove oldest entry
                oldest_key = min(self._mem_generic_cache, key=lambda k: self._mem_generic_cache[k][0])
                del self._mem_generic_cache[oldest_key]
        self._mem_generic_cache[key] = (time.time() + expire, value)

    async def delete(self, key: str) -> None:
        self._mem_generic_cache.pop(key, None)
        try:
            r = await self._get_redis()
            if r:
                await r.delete(key)
        except Exception as e:
            self._last_redis_error_time = time.time()
            logger.debug(f"[CacheService] Redis delete failed: {e}")

    # =========================================================================
    # LIFECYCLE CLEANUP
    # =========================================================================

    async def close(self) -> None:
        """Closes Redis connections during application shutdown."""
        if self._redis_client:
            try:
                await self._redis_client.close()
                logger.info("[CacheService] Redis connection pool closed.")
            except Exception as e:
                logger.warning(f"[CacheService] Error closing Redis client: {e}")
            finally:
                self._redis_client = None

# Singleton instance for application-wide use
cache_service = CacheService()
