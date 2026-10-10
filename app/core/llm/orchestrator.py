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
from app.core.llm.providers.qwen_provider import QwenProvider

logger = logging.getLogger(__name__)

class LLMService:
    """
    Centralized LLM Orchestrator & Helper.
    Manages primary and fallback LLM providers dynamically loaded from .env.
    Supports multi-tier fallback chains (e.g. Qwen -> DeepSeek -> Gemini).
    """

    def __init__(self):
        self._providers: Dict[str, BaseLLMProvider] = {}
        # Register default built-in providers
        self.register_provider(LLMProvider.QWEN.value, QwenProvider())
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

    def _normalize_provider_entry(self, raw_name: Optional[str]) -> tuple[str, Optional[str]]:
        """
        Normalizes a provider string like 'qwen', 'qwen3.7-max', 'deepseek', 'gemini'
        into (provider_key, optional_model).
        """
        if not raw_name:
            return (LLMProvider.QWEN.value, None)
        cleaned = raw_name.lower().strip()
        if cleaned.startswith("qwen"):
            model = None if cleaned == "qwen" else raw_name.strip()
            return (LLMProvider.QWEN.value, model)
        if cleaned.startswith("deepseek"):
            model = None if cleaned == "deepseek" else raw_name.strip()
            return (LLMProvider.DEEPSEEK.value, model)
        if cleaned.startswith("gemini"):
            model = None if cleaned == "gemini" else raw_name.strip()
            return (LLMProvider.GEMINI.value, model)
        return (cleaned, None)

    def _get_provider_chain(
        self,
        provider_override: Optional[str] = None,
        model_override: Optional[str] = None
    ) -> List[tuple[str, Optional[str], BaseLLMProvider]]:
        """
        Builds the ordered list of (provider_name, model, provider_instance) to attempt.
        Primary comes first, followed by fallbacks configured in .env (e.g. deepseek, gemini).
        """
        settings = get_settings()
        chain: List[tuple[str, Optional[str], BaseLLMProvider]] = []
        seen_providers: set[str] = set()

        # 1. Resolve Primary
        primary_raw = provider_override or settings.PRIMARY_LLM_PROVIDER or LLMProvider.QWEN.value
        p_name, p_model = self._normalize_provider_entry(primary_raw)
        effective_p_model = model_override or p_model
        p_prov = self.get_provider(p_name)
        if p_prov:
            chain.append((p_name, effective_p_model, p_prov))
            seen_providers.add(p_name)

        # 2. Resolve Fallbacks (e.g. ['deepseek', 'gemini'])
        for fb_raw in settings.fallback_llm_providers_list:
            fb_name, fb_model = self._normalize_provider_entry(fb_raw)
            if fb_name not in seen_providers:
                fb_prov = self.get_provider(fb_name)
                if fb_prov:
                    chain.append((fb_name, fb_model, fb_prov))
                    seen_providers.add(fb_name)

        return chain

    def _get_primary_provider_name(self) -> str:
        settings = get_settings()
        raw = settings.PRIMARY_LLM_PROVIDER or LLMProvider.QWEN.value
        name, _ = self._normalize_provider_entry(raw)
        return name

    def _get_fallback_provider_name(self) -> str:
        settings = get_settings()
        fallbacks = settings.fallback_llm_providers_list
        if fallbacks:
            name, _ = self._normalize_provider_entry(fallbacks[0])
            return name
        return LLMProvider.DEEPSEEK.value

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
        Generates a chat completion using the provider chain with automatic fallback across providers.
        """
        chain = self._get_provider_chain(provider_override=provider, model_override=model)
        if not chain:
            raise RuntimeError("No LLM providers are registered or available.")

        last_err: Optional[Exception] = None
        for i, (prov_name, prov_model, prov_inst) in enumerate(chain):
            max_attempts = 2
            next_name = chain[i + 1][0] if i + 1 < len(chain) else "none"
            for attempt in range(max_attempts):
                try:
                    return await prov_inst.generate_chat(
                        messages=messages,
                        model=prov_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        tools=tools,
                        response_format=response_format,
                    )
                except Exception as err:
                    last_err = err
                    err_s = str(err)
                    is_transient = any(c in err_s for c in ["429", "500", "502", "503", "UNAVAILABLE"])
                    if is_transient and attempt < max_attempts - 1:
                        logger.warning(f"[LLM] {prov_name} transient error ({err}), retrying in 1s...")
                        await asyncio.sleep(1.0)
                        continue
                    if i + 1 < len(chain):
                        logger.warning(f"[LLM] {prov_name} failed ({err}). Falling back to {next_name}.")
                    break

        raise RuntimeError(f"All providers in chain {[c[0] for c in chain]} failed. Last error: {last_err}")

    async def stream_chat(
        self,
        messages: List[ChatMessage],
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        thinking_budget: Optional[int] = None,
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        """
        Streams a chat completion using the provider chain with automatic fallback on initial stream error.
        """
        chain = self._get_provider_chain(provider_override=provider, model_override=model)
        if not chain:
            raise RuntimeError("No LLM providers are registered or available.")

        has_yielded = False
        last_err: Optional[Exception] = None

        for i, (prov_name, prov_model, prov_inst) in enumerate(chain):
            max_attempts = 2
            next_name = chain[i + 1][0] if i + 1 < len(chain) else "none"
            prov_failed = False

            if i > 0:
                logger.info(f"🔄 [LLM Fallback Triggered] Switching stream to fallback provider: {prov_name}")

            for attempt in range(max_attempts):
                try:
                    stream_kwargs: Dict[str, Any] = {
                        "messages": messages,
                        "model": prov_model,
                        "temperature": temperature,
                        "max_tokens": max_tokens,
                        "tools": tools,
                    }
                    if thinking_budget is not None:
                        import inspect
                        sig = inspect.signature(prov_inst.stream_chat)
                        if "thinking_budget" in sig.parameters:
                            stream_kwargs["thinking_budget"] = thinking_budget

                    stream_iter = prov_inst.stream_chat(**stream_kwargs).__aiter__()

                    FIRST_CHUNK_TIMEOUT = 15
                    deadline = asyncio.get_running_loop().time() + FIRST_CHUNK_TIMEOUT
                    try:
                        # Empty role/usage frames do not mean the model has responded.
                        while True:
                            first_chunk = await asyncio.wait_for(
                                anext(stream_iter),
                                timeout=max(0.001, deadline - asyncio.get_running_loop().time()),
                            )
                            if first_chunk.text or first_chunk.tool_calls:
                                break
                            yield first_chunk
                    except (asyncio.TimeoutError, TimeoutError):
                        await stream_iter.aclose()
                        raise TimeoutError(f"{prov_name} timed out after {FIRST_CHUNK_TIMEOUT}s waiting for first stream chunk")
                    except StopAsyncIteration:
                        prov_failed = True
                        break

                    if first_chunk.text or first_chunk.tool_calls:
                        has_yielded = True
                    yield first_chunk

                    async for chunk in stream_iter:
                        if chunk.text or chunk.tool_calls:
                            has_yielded = True
                        yield chunk

                    if has_yielded:
                        return

                    logger.warning(f"[LLM] Stream {prov_name} produced 0 text and 0 tools. Falling back to {next_name}.")
                    prov_failed = True
                    break
                except Exception as err:
                    last_err = err
                    if has_yielded:
                        # Mid-stream failure: partial text already sent, can't replay with fallback
                        logger.error(f"[LLM] {prov_name} failed mid-stream ({err}). Partial text already sent.")
                        raise err
                    err_s = str(err)
                    is_transient = any(c in err_s for c in ["429", "500", "502", "503", "UNAVAILABLE"])
                    if is_transient and attempt < max_attempts - 1:
                        logger.warning(f"[LLM] Stream {prov_name} transient error ({err}), retrying in 1s...")
                        await asyncio.sleep(1.0)
                        continue
                    prov_failed = True
                    if i + 1 < len(chain):
                        logger.warning(f"[LLM] Stream {prov_name} failed or timed out ({err}). Falling back to {next_name}.")
                    break

            if not prov_failed and has_yielded:
                return

        raise RuntimeError(f"All streaming providers in chain {[c[0] for c in chain]} failed. Last error: {last_err}")

    async def generate_json(
        self,
        messages: List[ChatMessage],
        provider: Optional[str] = None,
        model: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Generates and parses a JSON response using the provider chain with automatic fallback across providers.
        """
        chain = self._get_provider_chain(provider_override=provider, model_override=model)
        if not chain:
            raise RuntimeError("No LLM providers are registered or available.")

        last_err: Optional[Exception] = None
        for i, (prov_name, prov_model, prov_inst) in enumerate(chain):
            max_attempts = 2
            next_name = chain[i + 1][0] if i + 1 < len(chain) else "none"
            for attempt in range(max_attempts):
                try:
                    return await prov_inst.generate_json(
                        messages=messages,
                        model=prov_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                    )
                except Exception as err:
                    last_err = err
                    err_s = str(err)
                    is_transient = any(c in err_s for c in ["429", "500", "502", "503", "UNAVAILABLE"])
                    if is_transient and attempt < max_attempts - 1:
                        logger.warning(f"[LLM] JSON {prov_name} transient error ({err}), retrying in 1s...")
                        await asyncio.sleep(1.0)
                        continue
                    if i + 1 < len(chain):
                        logger.warning(f"[LLM] JSON {prov_name} failed ({err}). Falling back to {next_name}.")
                    break

        raise RuntimeError(f"All JSON providers in chain {[c[0] for c in chain]} failed. Last error: {last_err}")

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
        provider: Optional[str] = None,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Convenience helper to generate structured JSON from a simple prompt.
        Supports provider and model overrides (e.g. for high-reasoning routes).
        """
        messages = []
        if system_instruction:
            messages.append(ChatMessage(role=LLMRole.SYSTEM, content=system_instruction))
        messages.append(ChatMessage(role=LLMRole.USER, content=prompt))
        return await self.generate_json(
            messages=messages,
            provider=provider,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens
        )
