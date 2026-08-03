import logging
from slowapi import Limiter
from slowapi.util import get_remote_address
from app.core.config import get_settings

logger = logging.getLogger(__name__)

def _build_limiter() -> Limiter:
    """
    Build a Redis-backed rate limiter for shared counters across all Gunicorn workers.
    Falls back to in-memory if Redis is not configured or unavailable (safe for local dev).
    """
    settings = get_settings()
    redis_url = getattr(settings, "REDIS_URL", "")
    if redis_url:
        try:
            import redis
            r = redis.from_url(redis_url, socket_connect_timeout=1)
            r.ping()
            limiter = Limiter(
                key_func=get_remote_address,
                storage_uri=redis_url,
            )
            logger.info(f"[RateLimiter] Redis-backed rate limiter initialized: {redis_url}")
            return limiter
        except Exception as e:
            logger.warning(f"[RateLimiter] Failed to connect Redis rate limiter ({e}). Falling back to in-memory.")

    logger.warning("[RateLimiter] No REDIS_URL configured or reachable — using in-memory rate limiter (safe for local dev).")
    return Limiter(key_func=get_remote_address)

limiter = _build_limiter()
