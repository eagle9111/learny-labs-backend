import logging
import time
from typing import Any, AsyncGenerator, Callable, Coroutine
from google.genai.errors import APIError
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_fixed, before_sleep_log

logger = logging.getLogger(__name__)

class CircuitBreakerOpenException(Exception):
    pass

def should_retry_api_error(exception: BaseException) -> bool:
    if isinstance(exception, APIError):
        status_code = getattr(exception, 'code', 500)
        return status_code == 429 or status_code >= 500
    return False

def log_retry(retry_state):
    exc = retry_state.outcome.exception()
    attempt = retry_state.attempt_number
    logger.warning(f"⚠️ [LLM API Retry] Attempt {attempt}/4 failed ({type(exc).__name__}: {exc}). Retrying in 4s...")

resilient_retry = retry(
    wait=wait_fixed(4),
    stop=stop_after_attempt(4),
    retry=retry_if_exception(should_retry_api_error),
    before_sleep=log_retry,
    reraise=True
)

class LLMResilienceService:
    _consecutive_failures = 0
    _circuit_open_until = 0.0

    @classmethod
    def _check_circuit(cls):
        if time.time() < cls._circuit_open_until:
            raise CircuitBreakerOpenException("Circuit is open due to repeated LLM API failures. Please try again later.")

    @classmethod
    def _record_success(cls):
        cls._consecutive_failures = 0
        cls._circuit_open_until = 0.0

    @classmethod
    def _record_failure(cls):
        cls._consecutive_failures += 1
        if cls._consecutive_failures >= 5:
            logger.error("[LLMResilienceService] 5 consecutive failures reached. Opening circuit for 5 minutes.")
            cls._circuit_open_until = time.time() + 300  # 5 minutes

    @classmethod
    @resilient_retry
    async def generate_content_stream_safe(cls, client: Any, model: str, contents: Any, config: Any) -> Any:
        cls._check_circuit()
        try:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=contents,
                config=config
            )
            cls._record_success()
            return stream
        except Exception as e:
            cls._record_failure()
            raise e

    @classmethod
    @resilient_retry
    async def generate_content_safe(cls, client: Any, model: str, contents: Any, config: Any) -> Any:
        cls._check_circuit()
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config
            )
            cls._record_success()
            return response
        except Exception as e:
            cls._record_failure()
            raise e

llm_resilience_service = LLMResilienceService()

