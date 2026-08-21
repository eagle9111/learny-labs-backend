from functools import lru_cache
from app.core.llm.enums import LLMProvider, LLMRole, FinishReason
from app.core.llm.schemas import (
    ChatMessage,
    ToolDefinition,
    ToolFunction,
    ToolCall,
    ToolCallFunction,
    TokenUsage,
    LLMResponse,
    LLMStreamChunk,
)
from app.core.llm.base_provider import BaseLLMProvider
from app.core.llm.orchestrator import LLMService

_llm_service_instance: LLMService | None = None

def get_llm_service() -> LLMService:
    global _llm_service_instance
    if _llm_service_instance is None:
        _llm_service_instance = LLMService()
    return _llm_service_instance

class _LazyLLMServiceProxy:
    def __getattr__(self, name):
        return getattr(get_llm_service(), name)

llm_service: LLMService = _LazyLLMServiceProxy()  # type: ignore[assignment]

__all__ = [
    "LLMService",
    "get_llm_service",
    "llm_service",
    "LLMProvider",
    "LLMRole",
    "FinishReason",
    "ChatMessage",
    "ToolDefinition",
    "ToolFunction",
    "ToolCall",
    "ToolCallFunction",
    "TokenUsage",
    "LLMResponse",
    "LLMStreamChunk",
    "BaseLLMProvider",
]
