from abc import ABC, abstractmethod
from typing import AsyncGenerator, List, Optional, Dict, Any
from app.core.llm.enums import LLMProvider
from app.core.llm.schemas import ChatMessage, ToolDefinition, LLMResponse, LLMStreamChunk

class BaseLLMProvider(ABC):
    """
    Abstract base interface for all LLM providers (DeepSeek, Gemini, OpenAI, Claude, etc.).
    """
    provider_name: LLMProvider

    @abstractmethod
    async def generate_chat(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        """
        Executes a single chat completion request.
        """
        pass

    @abstractmethod
    def stream_chat(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        """
        Streams chat completion tokens and tool calls chunk by chunk.
        """
        pass

    @abstractmethod
    async def generate_json(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generates and parses a structured JSON response from the LLM.
        """
        pass
