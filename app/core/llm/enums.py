from enum import Enum

class LLMProvider(str, Enum):
    QWEN = "qwen"
    DEEPSEEK = "deepseek"
    GEMINI = "gemini"
    

class LLMRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"

class FinishReason(str, Enum):
    STOP = "stop"
    TOOL_CALLS = "tool_calls"
    LENGTH = "length"
    ERROR = "error"
    CONTENT_FILTER = "content_filter"
