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

resilient_retry = retry(
    wait=wait_fixed(4),
    stop=stop_after_attempt(4),
    retry=retry_if_exception(should_retry_api_error),
    before_sleep=before_sleep_log(logger, logging.WARNING),
    reraise=True
)

class LLMResilienceService:
    @staticmethod
    @resilient_retry
    async def generate_content_stream_safe(client: Any, model: str, contents: Any, config: Any) -> Any:
        try:
            stream = await client.aio.models.generate_content_stream(
                model=model,
                contents=contents,
                config=config
            )
            return stream
        except Exception as e:
            raise e

    @staticmethod
    @resilient_retry
    async def generate_content_safe(client: Any, model: str, contents: Any, config: Any) -> Any:
        try:
            response = await client.aio.models.generate_content(
                model=model,
                contents=contents,
                config=config
            )
            return response
        except Exception as e:
            raise e

llm_resilience_service = LLMResilienceService()
