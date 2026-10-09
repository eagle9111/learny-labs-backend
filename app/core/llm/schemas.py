from typing import Optional, Union, Dict, List, Any
from pydantic import BaseModel, Field
from app.core.llm.enums import LLMRole, FinishReason

class ToolCallFunction(BaseModel):
    name: str
    arguments: str  # JSON string of arguments

class ToolCall(BaseModel):
    id: str
    type: str = "function"
    function: ToolCallFunction
    thought_signature: Optional[str] = None

    @property
    def name(self) -> str:
        return self.function.name

    @property
    def arguments_json(self) -> str:
        return self.function.arguments

class ChatMessage(BaseModel):
    role: Union[LLMRole, str]
    content: Optional[Union[str, List[Dict[str, Any]]]] = None
    name: Optional[str] = None
    tool_call_id: Optional[str] = None
    tool_calls: Optional[List[ToolCall]] = None
    reasoning_content: Optional[str] = None

class ToolFunction(BaseModel):
    name: str
    description: Optional[str] = None
    parameters: Optional[Dict[str, Any]] = None

class ToolDefinition(BaseModel):
    type: str = "function"
    function: ToolFunction

class TokenUsage(BaseModel):
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0

class LLMResponse(BaseModel):
    text: str = ""
    tool_calls: List[ToolCall] = Field(default_factory=list)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    reasoning_content: Optional[str] = None
    finish_reason: str = FinishReason.STOP.value
    provider: str = ""
    model: str = ""

    @property
    def content(self) -> str:
        """Compatibility property for code expecting `.content` instead of `.text`."""
        return self.text

class LLMStreamChunk(BaseModel):
    text: str = ""
    tool_calls: List[ToolCall] = Field(default_factory=list)
    finish_reason: Optional[str] = None
    usage: Optional[TokenUsage] = None
    reasoning_content: Optional[str] = None
    provider: str = ""
    model: str = ""

    @property
    def content(self) -> str:
        """Compatibility property for code expecting `.content` instead of `.text`."""
        return self.text
