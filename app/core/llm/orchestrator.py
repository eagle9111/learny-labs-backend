import json
import asyncio
import logging
from typing import AsyncGenerator, List, Optional, Dict, Any, Union
from app.core.config import get_settings
from app.core.llm.base_provider import BaseLLMProvider
from app.core.llm.enums import LLMProvider, LLMRole
from app.core.llm.schemas import (
    ChatMessage,
    ToolDefinition,
    LLMResponse,
    LLMStreamChunk,
)
from app.core.llm.providers.deepseek_provider import DeepSeekProvider
from app.core.llm.providers.gemini_provider import GeminiProvider

logger = logging.getLogger(__name__)

class LLMService:
    """
    Centralized LLM Orchestrator & Helper.
    Manages primary and fallback LLM providers dynamically loaded from .env.
    Supports seamless fallback from DeepSeek to Gemini Flash or any configured fallback.
    """

    def __init__(self):
        self._providers: Dict[str, BaseLLMProvider] = {}
        # Register default built-in providers
        self.register_provider(LLMProvider.DEEPSEEK.value, DeepSeekProvider())
        self.register_provider(LLMProvider.GEMINI.value, GeminiProvider())

    def register_provider(self, name: str, provider: BaseLLMProvider) -> None:
        """
        Registers a new LLM provider into the service registry.
        """
        self._providers[name.lower().strip()] = provider
        logger.info(f"[LLM] Registered provider: {name}")

    def get_provider(self, name: str) -> Optional[BaseLLMProvider]:
        """
        Retrieves a registered provider by name.
        """
        return self._providers.get(name.lower().strip())

    def _get_primary_provider_name(self) -> str:
        settings = get_settings()
        return (settings.PRIMARY_LLM_PROVIDER or LLMProvider.DEEPSEEK.value).lower().strip()

    def _get_fallback_provider_name(self) -> str:
        settings = get_settings()
        return (settings.FALLBACK_LLM_PROVIDER or LLMProvider.GEMINI.value).lower().strip()

    async def generate_chat(
        self,
        messages: List[ChatMessage],
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        """
        Generates a chat completion using the primary provider, falling back to the secondary provider on error.
        """
        primary_name = provider or self._get_primary_provider_name()
        fallback_name = self._get_fallback_provider_name()
        primary_prov = self.get_provider(primary_name)
        fallback_prov = self.get_provider(fallback_name)

        if not primary_prov and not fallback_prov:
            raise RuntimeError(f"Neither primary provider '{primary_name}' nor fallback '{fallback_name}' are registered.")

        # Attempt primary provider with retry for transient errors
        if primary_prov:
            max_attempts = 2
            for attempt in range(max_attempts):
                try:
                    return await primary_prov.generate_chat(
                        messages=messages,
                        model=model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                        response_format=response_format,
                    )
                except Exception as primary_err:
                    err_s = str(primary_err)
                    is_transient = any(c in err_s for c in ["429", "500", "502", "503", "UNAVAILABLE"])
                    if is_transient and attempt < max_attempts - 1:
                        logger.warning(f"[LLM] {primary_name} transient error ({primary_err}), retrying in 1s...")
                        await asyncio.sleep(1.0)
                        continue
                    logger.warning(f"[LLM] {primary_name} failed ({primary_err}). Falling back to {fallback_name}.")
                    break

        # Attempt fallback provider
        if fallback_prov and fallback_prov != primary_prov:
            try:
                return await fallback_prov.generate_chat(
                    messages=messages,
                    model=None,  # Use fallback's default model from .env (e.g. GEMINI_MODEL)
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                    response_format=response_format,
                )
            except Exception as fallback_err:
                logger.error(f"[LLM] Fallback {fallback_name} failed: {fallback_err}")
                raise fallback_err

        raise RuntimeError(f"Primary provider '{primary_name}' failed and no fallback provider succeeded.")

    async def stream_chat(
        self,
        messages: List[ChatMessage],
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        """
        Streams a chat completion using the primary provider with automatic fallback on initial stream error.
        """
        primary_name = provider or self._get_primary_provider_name()
        fallback_name = self._get_fallback_provider_name()
        primary_prov = self.get_provider(primary_name)
        fallback_prov = self.get_provider(fallback_name)

        has_yielded = False
        primary_failed = False

        if primary_prov:
            max_attempts = 2
            for attempt in range(max_attempts):
                try:
                    stream_iter = primary_prov.stream_chat(
                        messages=messages,
                        model=model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                    ).__aiter__()

                    # Guard against primary provider hanging on initial connection or TTFT.
                    # DeepSeek or other cloud APIs may stall under load without erroring.
                    FIRST_CHUNK_TIMEOUT = 7.0
                    try:
                        first_chunk = await asyncio.wait_for(
                            anext(stream_iter),
                            timeout=FIRST_CHUNK_TIMEOUT,
                        )
                    except (asyncio.TimeoutError, TimeoutError):
                        raise TimeoutError(f"{primary_name} timed out after {FIRST_CHUNK_TIMEOUT}s waiting for first stream chunk")

                    if first_chunk.text or first_chunk.tool_calls:
                        has_yielded = True
                    yield first_chunk

                    async for chunk in stream_iter:
                        if chunk.text or chunk.tool_calls:
                            has_yielded = True
                        yield chunk

                    if has_yielded:
                        return
                    logger.warning(f"[LLM] Stream {primary_name} produced 0 text and 0 tools. Falling back to {fallback_name}.")
                    primary_failed = True
                    break
                except Exception as primary_err:
                    if has_yielded:
                        # Mid-stream failure: partial text already sent, can't replay with fallback
                        logger.error(f"[LLM] {primary_name} failed mid-stream ({primary_err}). Partial text already sent.")
                        raise primary_err
                    err_s = str(primary_err)
                    is_transient = any(c in err_s for c in ["429", "500", "502", "503", "UNAVAILABLE"])
                    if is_transient and attempt < max_attempts - 1:
                        logger.warning(f"[LLM] Stream {primary_name} transient error ({primary_err}), retrying in 1s...")
                        await asyncio.sleep(1.0)
                        continue
                    primary_failed = True
                    logger.warning(f"[LLM] Stream {primary_name} failed or timed out ({primary_err}). Falling back to {fallback_name}.")
                    break

        if (primary_failed or not primary_prov) and fallback_prov and fallback_prov != primary_prov:
            try:
                logger.info(f"🔄 [LLM Fallback Triggered] Switching stream to fallback provider: {fallback_name}")
                stream_iter = fallback_prov.stream_chat(
                    messages=messages,
                    model=None,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    tools=tools,
                )
                async for chunk in stream_iter:
                    yield chunk
                return
            except Exception as fallback_err:
                logger.error(f"[LLM] Fallback {fallback_name} stream failed: {fallback_err}")
                raise fallback_err

    async def generate_json(
        self,
        messages: List[ChatMessage],
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generates and parses a JSON response using primary provider with automatic fallback.
        """
        primary_name = provider or self._get_primary_provider_name()
        fallback_name = self._get_fallback_provider_name()
        primary_prov = self.get_provider(primary_name)
        fallback_prov = self.get_provider(fallback_name)

        if primary_prov:
            max_attempts = 2
            for attempt in range(max_attempts):
                try:
                    return await primary_prov.generate_json(
                        messages=messages,
                        model=model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                except Exception as primary_err:
                    err_s = str(primary_err)
                    is_transient = any(c in err_s for c in ["429", "500", "502", "503", "UNAVAILABLE"])
                    if is_transient and attempt < max_attempts - 1:
                        logger.warning(f"[LLM] JSON {primary_name} transient error ({primary_err}), retrying in 1s...")
                        await asyncio.sleep(1.0)
                        continue
                    logger.warning(f"[LLM] JSON {primary_name} failed ({primary_err}). Falling back to {fallback_name}.")
                    break

        if fallback_prov and fallback_prov != primary_prov:
            try:
                return await fallback_prov.generate_json(
                    messages=messages,
                    model=None,
                    temperature=temperature,
                    max_tokens=max_tokens,
                )
            except Exception as fallback_err:
                logger.error(f"[LLM] Fallback {fallback_name} JSON failed: {fallback_err}")
                raise fallback_err

        raise RuntimeError("Failed to generate JSON with both primary and fallback providers.")

    async def generate_text(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
    ) -> str:
        """
        Convenience helper to generate text from a simple prompt.
        """
        messages = []
        if system_instruction:
            messages.append(ChatMessage(role=LLMRole.SYSTEM, content=system_instruction))
        messages.append(ChatMessage(role=LLMRole.USER, content=prompt))
        resp = await self.generate_chat(messages=messages, temperature=temperature, max_tokens=max_tokens)
        return resp.text

    async def generate_json_from_prompt(
        self,
        prompt: str,
        system_instruction: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Convenience helper to generate structured JSON from a simple prompt.
        """
        messages = []
        if system_instruction:
            messages.append(ChatMessage(role=LLMRole.SYSTEM, content=system_instruction))
        messages.append(ChatMessage(role=LLMRole.USER, content=prompt))
        return await self.generate_json(messages=messages, temperature=temperature, max_tokens=max_tokens)
