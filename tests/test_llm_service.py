import pytest
import pytest_asyncio
from app.core.config import get_settings
from app.core.llm import (
    llm_service,
    ChatMessage,
    LLMRole,
    LLMProvider,
    ToolDefinition,
    ToolFunction,
)

def test_llm_settings():
    settings = get_settings()
    assert settings.PRIMARY_LLM_PROVIDER == "deepseek"
    assert settings.FALLBACK_LLM_PROVIDER == "gemini"
    assert settings.DEEPSEEK_MODEL == "deepseek-chat"
    assert settings.GEMINI_MODEL == "gemini-3.1-flash-lite"
    assert settings.DEEPSEEK_API_KEY != ""
    assert settings.GEMINI_API_KEY != ""

@pytest.mark.asyncio
async def test_llm_generate_text_fallback():
    result = await llm_service.generate_text(
        prompt="Say the word 'ANTIGRAVITY' and nothing else.",
        temperature=0.1,
    )
    assert result is not None
    assert len(result.strip()) > 0
    assert "ANTIGRAVITY" in result.upper()

@pytest.mark.asyncio
async def test_llm_generate_json_fallback():
    result = await llm_service.generate_json_from_prompt(
        prompt="Return a JSON object with keys: 'status' with value 'ok', and 'items_count' with integer 5.",
        temperature=0.1,
    )
    assert isinstance(result, dict)
    assert result.get("status") == "ok"
    assert result.get("items_count") == 5

@pytest.mark.asyncio
async def test_llm_stream_chat_fallback():
    messages = [ChatMessage(role=LLMRole.USER, content="Count from 1 to 3 separated by commas.")]
    stream = llm_service.stream_chat(messages=messages, temperature=0.1)
    
    collected_text = ""
    async for chunk in stream:
        if chunk.text:
            collected_text += chunk.text
            
    assert len(collected_text.strip()) > 0
    assert "1" in collected_text and "2" in collected_text and "3" in collected_text
