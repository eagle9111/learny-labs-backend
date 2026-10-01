import json
import logging
from typing import AsyncGenerator, List, Optional, Dict, Any
import httpx
from app.core.config import get_settings
from app.core.llm.base_provider import BaseLLMProvider
from app.core.llm.enums import LLMProvider, FinishReason, LLMRole
from app.core.llm.schemas import (
    ChatMessage,
    ToolDefinition,
    ToolCall,
    ToolCallFunction,
    TokenUsage,
    LLMResponse,
    LLMStreamChunk,
)

logger = logging.getLogger(__name__)

def _normalize_json_schema(schema: Any) -> Any:
    if isinstance(schema, dict):
        new_dict: Dict[str, Any] = {}
        for k, v in schema.items():
            if k == "type" and isinstance(v, str):
                new_dict[k] = v.lower()
            else:
                new_dict[k] = _normalize_json_schema(v)
        return new_dict
    elif isinstance(schema, list):
        return [_normalize_json_schema(item) for item in schema]
    return schema

def _parse_token_usage(usage_raw: Optional[Dict[str, Any]]) -> Optional[TokenUsage]:
    if not usage_raw:
        return None
    prompt_toks = usage_raw.get("prompt_tokens", 0)
    hit_tokens = usage_raw.get("prompt_cache_hit_tokens", 0)
    miss_tokens = usage_raw.get("prompt_cache_miss_tokens", 0)
    if not hit_tokens and "prompt_tokens_details" in usage_raw:
        hit_tokens = usage_raw["prompt_tokens_details"].get("cached_tokens", 0)
    if not miss_tokens and hit_tokens and prompt_toks:
        miss_tokens = max(0, prompt_toks - hit_tokens)
    return TokenUsage(
        prompt_tokens=prompt_toks,
        completion_tokens=usage_raw.get("completion_tokens", 0),
        total_tokens=usage_raw.get("total_tokens", 0),
        prompt_cache_hit_tokens=hit_tokens,
        prompt_cache_miss_tokens=miss_tokens,
    )

def _normalize_model_name(model_name: Optional[str]) -> str:
    m = (model_name or "").lower().strip()
    if m in ["deepseek-flash", "deepseek-v4.1-flash", "flash"]:
        return "deepseek-chat"
    if m in ["deepseek-v4-pro", "deepseek-v4-pro-0813", "deepseek-pro", "pro"]:
        return "deepseek-reasoner"
    return model_name or "deepseek-chat"

class DeepSeekProvider(BaseLLMProvider):
    provider_name = LLMProvider.DEEPSEEK

    def __init__(self):
        self._settings = get_settings()

    def _get_api_key(self) -> str:
        return self._settings.DEEPSEEK_API_KEY

    def _get_base_url(self) -> str:
        return (self._settings.DEEPSEEK_BASE_URL or "https://api.deepseek.com").rstrip("/")

    def _get_default_model(self) -> str:
        raw = self._settings.DEEPSEEK_MODEL or "deepseek-chat"
        return _normalize_model_name(raw)

    def _format_messages_for_api(self, messages: List[ChatMessage]) -> List[Dict[str, Any]]:
        api_messages: List[Dict[str, Any]] = []
        pending_tool_call_ids: List[str] = []

        for msg in messages:
            role_val = msg.role.value if isinstance(msg.role, LLMRole) else str(msg.role)
            content_val = msg.content if msg.content is not None else ""

            # DeepSeek requires strict role alternation: merge consecutive user messages
            if (
                role_val == "user"
                and api_messages
                and api_messages[-1]["role"] == "user"
                and "tool_calls" not in api_messages[-1]
                and not msg.tool_calls
            ):
                prev_content = api_messages[-1].get("content")
                if isinstance(prev_content, list) or isinstance(content_val, list):
                    prev_list = prev_content if isinstance(prev_content, list) else [{"type": "text", "text": str(prev_content or "")}]
                    new_list = content_val if isinstance(content_val, list) else [{"type": "text", "text": str(content_val or "")}]
                    api_messages[-1]["content"] = prev_list + new_list
                else:
                    prev_text = prev_content or ""
                    api_messages[-1]["content"] = f"{prev_text}\n\n{content_val}".strip()
                continue

            item: Dict[str, Any] = {"role": role_val, "content": content_val}

            if msg.name:
                item["name"] = msg.name

            if msg.tool_calls:
                formatted_calls = []
                for idx, tc in enumerate(msg.tool_calls):
                    call_id = tc.id or f"call_{tc.function.name}_{idx}"
                    formatted_calls.append({
                        "id": call_id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name,
                            "arguments": tc.function.arguments,
                        },
                    })
                    pending_tool_call_ids.append(call_id)
                item["tool_calls"] = formatted_calls
                if role_val == "assistant":
                    item["reasoning_content"] = msg.reasoning_content or ""

            if role_val == "tool":
                t_id = msg.tool_call_id
                if not t_id and pending_tool_call_ids:
                    t_id = pending_tool_call_ids.pop(0)
                elif t_id and t_id in pending_tool_call_ids:
                    pending_tool_call_ids.remove(t_id)
                elif not t_id:
                    t_id = msg.name or "call_tool"
                item["tool_call_id"] = t_id

            api_messages.append(item)
        return api_messages

    def _format_tools_for_api(self, tools: Optional[List[ToolDefinition]]) -> Optional[List[Dict[str, Any]]]:
        if not tools:
            return None
        formatted: List[Dict[str, Any]] = []
        for t in tools:
            tool_dict: Dict[str, Any] = {
                "type": "function",
                "function": {
                    "name": t.function.name,
                },
            }
            if t.function.description:
                tool_dict["function"]["description"] = t.function.description
            if t.function.parameters:
                tool_dict["function"]["parameters"] = _normalize_json_schema(t.function.parameters)
            formatted.append(tool_dict)
        return formatted

    async def generate_chat(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        api_key = self._get_api_key()
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY is not configured in backend .env file")

        target_model = _normalize_model_name(model) if model else self._get_default_model()
        url = f"{self._get_base_url()}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        formatted_messages = self._format_messages_for_api(messages)

        # DeepSeek API requirement: Prompt must contain the word 'json' when response_format is json_object
        if response_format and response_format.get("type") == "json_object":
            has_json = any("json" in (m.get("content") or "").lower() for m in formatted_messages)
            if not has_json:
                if formatted_messages and formatted_messages[0].get("role") == "system":
                    formatted_messages[0]["content"] = (
                        (formatted_messages[0].get("content") or "") + "\nRespond strictly in valid JSON format."
                    )
                else:
                    formatted_messages.insert(
                        0,
                        {"role": "system", "content": "You are a helpful assistant. You must respond strictly with a valid JSON object."},
                    )

        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": formatted_messages,
            "temperature": temperature,
        }
        # DeepSeek models (especially reasoning ones like v4-flash) include reasoning_tokens in max_tokens.
        # Ensure sufficient headroom (min 8192 for tools, min 4096 for general reasoning).
        effective_max = max(max_tokens or 0, 8192) if tools else (max(max_tokens, 4096) if max_tokens else 4096)
        payload["max_tokens"] = effective_max
        if tools:
            formatted_tools = self._format_tools_for_api(tools)
            if formatted_tools:
                payload["tools"] = formatted_tools
        if response_format:
            payload["response_format"] = response_format

        # Disable thinking mode by default for zero-delay voice streaming and minimal token cost
        if not getattr(self._settings, "DEEPSEEK_ENABLE_THINKING", False):
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["thinking"] = {"type": "enabled"}

        http_timeout = httpx.Timeout(timeout=15.0, connect=5.0)
        async with httpx.AsyncClient(timeout=http_timeout) as client:
            resp = await client.post(url, headers=headers, json=payload)
            if resp.status_code != 200:
                error_body = resp.text
                logger.warning(f"[DeepSeek] HTTP {resp.status_code}: {error_body}")
                raise RuntimeError(f"DeepSeek HTTP {resp.status_code}: {error_body}")

            data = resp.json()
            choice = data.get("choices", [{}])[0]
            msg_obj = choice.get("message", {})
            raw_text = msg_obj.get("content") or ""
            finish_reason = choice.get("finish_reason", FinishReason.STOP.value)

            tool_calls: List[ToolCall] = []
            for tc_raw in msg_obj.get("tool_calls", []):
                fn = tc_raw.get("function", {})
                tool_calls.append(
                    ToolCall(
                        id=tc_raw.get("id", ""),
                        function=ToolCallFunction(
                            name=fn.get("name", ""),
                            arguments=fn.get("arguments", "{}"),
                        ),
                    )
                )

            usage = _parse_token_usage(data.get("usage")) or TokenUsage()

            return LLMResponse(
                text=raw_text,
                tool_calls=tool_calls,
                usage=usage,
                finish_reason=finish_reason,
                provider=self.provider_name.value,
                model=target_model,
            )

    async def stream_chat(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
    ) -> AsyncGenerator[LLMStreamChunk, None]:
        api_key = self._get_api_key()
        if not api_key:
            raise ValueError("DEEPSEEK_API_KEY is not configured in backend .env file")

        target_model = _normalize_model_name(model) if model else self._get_default_model()
        url = f"{self._get_base_url()}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        payload: Dict[str, Any] = {
            "model": target_model,
            "messages": self._format_messages_for_api(messages),
            "temperature": temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        # DeepSeek models (especially reasoning ones like v4-flash) include reasoning_tokens in max_tokens.
        # Ensure sufficient headroom (min 8192 for tools, min 4096 for general reasoning).
        effective_max = max(max_tokens or 0, 8192) if tools else (max(max_tokens, 4096) if max_tokens else 4096)
        payload["max_tokens"] = effective_max
        if tools:
            formatted_tools = self._format_tools_for_api(tools)
            if formatted_tools:
                payload["tools"] = formatted_tools

        # Disable thinking mode by default for zero-delay voice streaming and minimal token cost
        if not getattr(self._settings, "DEEPSEEK_ENABLE_THINKING", False):
            payload["thinking"] = {"type": "disabled"}
        else:
            payload["thinking"] = {"type": "enabled"}

        logger.info(f"🌐 [DeepSeek API Stream Request] model={target_model} | messages={len(payload.get('messages', []))} | tools={len(payload.get('tools', []))} | max_tokens={effective_max} | thinking={payload.get('thinking', {}).get('type')}")

        # DeepSeek API can experience heavy latency or dropped connections.
        # Use explicit connect and read timeouts so stalls trigger fast fallback.
        http_timeout = httpx.Timeout(timeout=60.0, connect=8.0, read=15.0)
        async with httpx.AsyncClient(timeout=http_timeout) as client:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code != 200:
                    body = await resp.aread()
                    error_msg = body.decode("utf-8", errors="replace")
                    logger.error(f"❌ [DeepSeek] Stream HTTP {resp.status_code}: {error_msg}")
                    raise RuntimeError(f"DeepSeek Stream HTTP {resp.status_code}: {error_msg}")

                # Accumulate partial tool calls if streaming in chunks
                partial_tool_calls: Dict[int, Dict[str, Any]] = {}

                async for line in resp.aiter_lines():
                    line = line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if line.startswith("data: "):
                        data_str = line[6:].strip()
                    else:
                        data_str = line

                    if data_str == "[DONE]":
                        break

                    try:
                        data = json.loads(data_str)
                    except Exception:
                        continue

                    if "error" in data:
                        err_obj = data["error"]
                        err_msg = err_obj.get("message") if isinstance(err_obj, dict) else str(err_obj)
                        logger.warning(f"[DeepSeek] SSE stream error: {err_msg}")
                        raise RuntimeError(f"DeepSeek SSE error: {err_msg}")

                    choices = data.get("choices", [])
                    if not choices:
                        # Check usage metadata in final chunk if present
                        usage_obj = _parse_token_usage(data.get("usage"))
                        if usage_obj:
                            yield LLMStreamChunk(
                                usage=usage_obj,
                                provider=self.provider_name.value,
                                model=target_model,
                            )
                        continue

                    choice = choices[0]
                    delta = choice.get("delta", {})
                    finish_reason = choice.get("finish_reason")
                    delta_text = delta.get("content") or ""
                    delta_reasoning = delta.get("reasoning_content") or ""

                    # Collect streamed tool calls
                    streamed_tool_calls: List[ToolCall] = []
                    delta_tools = delta.get("tool_calls")
                    if delta_tools:
                        for dt in delta_tools:
                            idx = dt.get("index", 0)
                            if idx not in partial_tool_calls:
                                partial_tool_calls[idx] = {
                                    "id": dt.get("id", ""),
                                    "name": dt.get("function", {}).get("name", ""),
                                    "arguments": dt.get("function", {}).get("arguments", ""),
                                }
                            else:
                                if dt.get("id"):
                                    partial_tool_calls[idx]["id"] = dt["id"]
                                if dt.get("function", {}).get("name"):
                                    partial_tool_calls[idx]["name"] += dt["function"]["name"]
                                if dt.get("function", {}).get("arguments"):
                                    partial_tool_calls[idx]["arguments"] += dt["function"]["arguments"]

                    if finish_reason == "tool_calls" or (finish_reason and partial_tool_calls):
                        for idx_k, tc_accum in sorted(partial_tool_calls.items()):
                            if tc_accum.get("name"):
                                streamed_tool_calls.append(
                                    ToolCall(
                                        id=tc_accum["id"] or f"call_{idx_k}",
                                        function=ToolCallFunction(
                                            name=tc_accum["name"],
                                            arguments=tc_accum["arguments"],
                                        ),
                                    )
                                )
                        partial_tool_calls.clear()

                    usage_obj = _parse_token_usage(data.get("usage"))

                    yield LLMStreamChunk(
                        text=delta_text,
                        tool_calls=streamed_tool_calls,
                        usage=usage_obj,
                        finish_reason=finish_reason,
                        reasoning_content=delta_reasoning,
                        provider=self.provider_name.value,
                        model=target_model,
                    )

                if partial_tool_calls:
                    remaining_calls = []
                    for idx_k, tc_accum in sorted(partial_tool_calls.items()):
                        if tc_accum.get("name"):
                            remaining_calls.append(
                                ToolCall(
                                    id=tc_accum["id"] or f"call_{idx_k}",
                                    function=ToolCallFunction(
                                        name=tc_accum["name"],
                                        arguments=tc_accum["arguments"],
                                    ),
                                )
                            )
                    partial_tool_calls.clear()
                    if remaining_calls:
                        yield LLMStreamChunk(
                            text="",
                            tool_calls=remaining_calls,
                            finish_reason="tool_calls",
                            provider=self.provider_name.value,
                            model=target_model,
                        )

    async def generate_json(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.2,
        max_tokens: Optional[int] = None,
    ) -> Dict[str, Any]:
        resp = await self.generate_chat(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            response_format={"type": "json_object"},
        )
        text = resp.text.strip()
        clean_text = text
        if clean_text.startswith("```"):
            lines = clean_text.splitlines()
            if lines and lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].strip() == "```":
                lines = lines[:-1]
            clean_text = "\n".join(lines).strip()
        try:
            return json.loads(clean_text, strict=False)
        except Exception:
            first_brace = clean_text.find("{")
            last_brace = clean_text.rfind("}")
            if first_brace != -1 and last_brace != -1 and last_brace > first_brace:
                return json.loads(clean_text[first_brace:last_brace + 1], strict=False)
            raise
