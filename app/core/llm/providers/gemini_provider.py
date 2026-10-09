import json
import logging
import asyncio
from typing import AsyncGenerator, List, Optional, Dict, Any, cast, Union
from google import genai
from google.genai import types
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

class GeminiProvider(BaseLLMProvider):
    provider_name = LLMProvider.GEMINI

    def __init__(self):
        self._settings = get_settings()
        self._client: Optional[genai.Client] = None

    def _get_client(self) -> genai.Client:
        if self._client is None:
            api_key = self._settings.GEMINI_API_KEY
            if not api_key:
                raise ValueError("GEMINI_API_KEY is not configured in backend .env file")
            self._client = genai.Client(api_key=api_key)
        return self._client

    def _get_default_model(self) -> str:
        return self._settings.GEMINI_MODEL or "gemini-3.1-flash-lite"

    @staticmethod
    def _format_content_to_str(content: Optional[Union[str, List[Dict[str, Any]]]]) -> str:
        if not content:
            return ""
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            chunks: List[str] = []
            for item in content:
                if isinstance(item, dict):
                    if "text" in item and isinstance(item["text"], str):
                        chunks.append(item["text"])
                    elif "content" in item and isinstance(item["content"], str):
                        chunks.append(item["content"])
                    else:
                        chunks.append(json.dumps(item))
                else:
                    chunks.append(str(item))
            return "\n".join(chunks)
        return str(content)

    def _convert_messages_to_gemini(
        self, messages: List[ChatMessage]
    ) -> tuple[Optional[str], List[types.ContentUnion]]:
        system_instruction: Optional[str] = None
        contents: List[types.ContentUnion] = []

        for msg in messages:
            role_str = msg.role.value if isinstance(msg.role, LLMRole) else str(msg.role)
            if role_str == LLMRole.SYSTEM.value:
                content_text = self._format_content_to_str(msg.content)
                if content_text:
                    if system_instruction:
                        system_instruction += f"\n{content_text}"
                    else:
                        system_instruction = content_text
                continue

            parts: List[types.Part] = []
            if msg.content and role_str != LLMRole.TOOL.value:
                content_text = self._format_content_to_str(msg.content)
                if content_text:
                    parts.append(types.Part.from_text(text=content_text))

            if msg.tool_calls:
                for tc in msg.tool_calls:
                    try:
                        args_dict = json.loads(tc.function.arguments) if isinstance(tc.function.arguments, str) else tc.function.arguments
                    except Exception:
                        args_dict = {}
                    fc_part = types.Part(
                        function_call=types.FunctionCall(
                            id=tc.id,
                            name=tc.function.name,
                            args=args_dict,
                        )
                    )
                    if tc.thought_signature:
                        fc_part.thought_signature = tc.thought_signature.encode('utf-8')
                    parts.append(fc_part)

            if role_str == LLMRole.TOOL.value:
                try:
                    response_obj = json.loads(msg.content or "{}") if isinstance(msg.content, str) else (msg.content or {})
                except Exception:
                    response_obj = {"result": msg.content or ""}
                
                parts.append(
                    types.Part.from_function_response(
                        name=msg.name or "tool",
                        response=response_obj if isinstance(response_obj, dict) else {"result": response_obj},
                    )
                )
                gemini_role = "user"
            elif role_str == LLMRole.ASSISTANT.value:
                gemini_role = "model"
            else:
                gemini_role = "user"

            if parts:
                contents.append(types.Content(role=gemini_role, parts=parts))

        return system_instruction, contents

    def _convert_tools_to_gemini(self, tools: Optional[List[ToolDefinition]]) -> Optional[List[types.Tool]]:
        if not tools:
            return None
        declarations = []
        for t in tools:
            param_schema = None
            if t.function.parameters:
                # Use parameter dict or convert to types.Schema if needed
                param_schema = t.function.parameters
            
            declarations.append(
                types.FunctionDeclaration(
                    name=t.function.name,
                    description=t.function.description or "",
                    parameters=cast(Optional[types.Schema], param_schema),
                )
            )
        if declarations:
            return [types.Tool(function_declarations=declarations)]
        return None

    async def generate_chat(
        self,
        messages: List[ChatMessage],
        model: Optional[str] = None,
        temperature: float = 0.7,
        max_tokens: Optional[int] = None,
        tools: Optional[List[ToolDefinition]] = None,
        response_format: Optional[Dict[str, str]] = None,
    ) -> LLMResponse:
        client = self._get_client()
        target_model = model or self._get_default_model()
        system_instruction, contents = self._convert_messages_to_gemini(messages)
        gemini_tools = self._convert_tools_to_gemini(tools)

        config_kwargs: Dict[str, Any] = {
            "temperature": temperature,
            "thinking_config": types.ThinkingConfig(thinking_budget=0),
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        effective_max = max(max_tokens or 0, 8192) if tools else (max(max_tokens, 4096) if max_tokens else 4096)
        config_kwargs["max_output_tokens"] = effective_max
        if gemini_tools:
            config_kwargs["tools"] = gemini_tools
        if response_format and response_format.get("type") == "json_object":
            config_kwargs["response_mime_type"] = "application/json"

        config = types.GenerateContentConfig(**config_kwargs)

        response = None
        max_attempts = 2
        for attempt in range(max_attempts):
            try:
                response = await client.aio.models.generate_content(
                    model=target_model,
                    contents=contents,
                    config=config,
                )
                break
            except Exception as e:
                err_s = str(e)
                if ("503" in err_s or "UNAVAILABLE" in err_s) and attempt < max_attempts - 1:
                    logger.warning(f"[Gemini] Transient 503, retrying in 0.8s...")
                    await asyncio.sleep(0.8)
                else:
                    raise e

        if response is None:
            raise RuntimeError("Gemini generate_content returned no response")

        raw_text = ""
        tool_calls: List[ToolCall] = []

        if response.candidates and len(response.candidates) > 0:
            cand = response.candidates[0]
            if cand.content and cand.content.parts:
                for p in cand.content.parts:
                    if getattr(p, "thought", False):
                        continue
                    if getattr(p, "text", None) and p.text:
                        raw_text += p.text
                    fc = getattr(p, "function_call", None)
                    if fc:
                        call_id = fc.id or fc.name or ""
                        func_name = fc.name or ""
                        ts = getattr(p, "thought_signature", None)
                        ts_str = ts.decode('utf-8', errors='replace') if isinstance(ts, (bytes, bytearray)) else (str(ts) if ts else None)
                        tool_calls.append(
                            ToolCall(
                                id=call_id,
                                function=ToolCallFunction(
                                    name=func_name,
                                    arguments=json.dumps(fc.args or {}),
                                ),
                                thought_signature=ts_str,
                            )
                        )

        usage = TokenUsage()
        if getattr(response, "usage_metadata", None):
            md = response.usage_metadata
            usage = TokenUsage(
                prompt_tokens=getattr(md, "prompt_token_count", 0) or 0,
                completion_tokens=getattr(md, "candidates_token_count", 0) or 0,
                total_tokens=getattr(md, "total_token_count", 0) or 0,
            )

        finish_reason = FinishReason.STOP.value
        if tool_calls:
            finish_reason = FinishReason.TOOL_CALLS.value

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
        client = self._get_client()
        target_model = model or self._get_default_model()
        system_instruction, contents = self._convert_messages_to_gemini(messages)
        gemini_tools = self._convert_tools_to_gemini(tools)

        config_kwargs: Dict[str, Any] = {
            "temperature": temperature,
            "thinking_config": types.ThinkingConfig(thinking_budget=0),
        }
        if system_instruction:
            config_kwargs["system_instruction"] = system_instruction
        effective_max = max(max_tokens or 0, 8192) if tools else (max(max_tokens, 4096) if max_tokens else 4096)
        config_kwargs["max_output_tokens"] = effective_max
        if gemini_tools:
            config_kwargs["tools"] = gemini_tools

        config = types.GenerateContentConfig(**config_kwargs)

        logger.info(f"🌐 [Gemini API Stream Request] model={target_model} | contents_count={len(contents)} | tools={len(gemini_tools or [])} | max_tokens={max_tokens}")

        seen_call_keys = set()
        max_attempts = 2
        for attempt in range(max_attempts):
            yielded_any = False
            try:
                stream = await client.aio.models.generate_content_stream(
                    model=target_model,
                    contents=contents,
                    config=config,
                )
                async for chunk in stream:
                    chunk_text = ""
                    chunk_tool_calls: List[ToolCall] = []

                    if chunk.candidates and len(chunk.candidates) > 0:
                        cand = chunk.candidates[0]
                        if cand.content and cand.content.parts:
                            for p in cand.content.parts:
                                if getattr(p, "thought", False):
                                    continue
                                if getattr(p, "text", None) and p.text:
                                    chunk_text += p.text
                                fc = getattr(p, "function_call", None)
                                if fc:
                                    call_id = fc.id or fc.name or ""
                                    func_name = fc.name or ""
                                    call_key = call_id or (func_name, json.dumps(fc.args or {}, sort_keys=True))
                                    ts = getattr(p, "thought_signature", None)
                                    if call_key not in seen_call_keys:
                                        seen_call_keys.add(call_key)
                                        chunk_tool_calls.append(
                                            ToolCall(
                                                id=call_id,
                                                function=ToolCallFunction(
                                                    name=func_name,
                                                    arguments=json.dumps(fc.args or {}),
                                                ),
                                                thought_signature=ts if isinstance(ts, str) else None,
                                            )
                                        )

                    usage = None
                    if getattr(chunk, "usage_metadata", None):
                        md = chunk.usage_metadata
                        usage = TokenUsage(
                            prompt_tokens=getattr(md, "prompt_token_count", 0) or 0,
                            completion_tokens=getattr(md, "candidates_token_count", 0) or 0,
                            total_tokens=getattr(md, "total_token_count", 0) or 0,
                        )

                    finish_reason = None
                    if chunk.candidates and len(chunk.candidates) > 0:
                        fr = getattr(chunk.candidates[0], "finish_reason", None)
                        if fr is not None:
                            finish_reason = str(fr)

                    if chunk_text or chunk_tool_calls or usage or finish_reason:
                        yielded_any = True
                        yield LLMStreamChunk(
                            text=chunk_text,
                            tool_calls=chunk_tool_calls,
                            finish_reason=finish_reason,
                            usage=usage,
                            provider=self.provider_name.value,
                            model=target_model,
                        )
                break
            except Exception as e:
                err_s = str(e)
                if not yielded_any and ("503" in err_s or "UNAVAILABLE" in err_s or "429" in err_s) and attempt < max_attempts - 1:
                    logger.warning(f"[Gemini] Transient stream error, retrying in 0.8s...")
                    await asyncio.sleep(0.8)
                else:
                    raise e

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
