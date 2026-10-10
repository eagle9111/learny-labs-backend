import pytest
from app.core.config import get_settings
from app.core.llm import (
    llm_service,
    ChatMessage,
    LLMRole,
    LLMProvider,
)

def test_llm_settings():
    settings = get_settings()
    assert settings.PRIMARY_LLM_PROVIDER == "qwen"
    assert "deepseek" in settings.fallback_llm_providers_list
    assert "gemini" in settings.fallback_llm_providers_list
    assert settings.QWEN_MODEL == "qwen3.8-flash"
    assert settings.QWEN_API_KEY != ""
    assert settings.DEEPSEEK_API_KEY != ""
    assert settings.GEMINI_API_KEY != ""

@pytest.mark.asyncio
async def test_llm_generate_text_primary():
    result = await llm_service.generate_text(
        prompt="Say the word 'ANTIGRAVITY' and nothing else.",
        temperature=0.1,
    )
    assert result is not None
    assert len(result.strip()) > 0
    assert "ANTIGRAVITY" in result.upper()

@pytest.mark.asyncio
async def test_llm_generate_json_primary():
    result = await llm_service.generate_json_from_prompt(
        prompt="Return a JSON object with keys: 'status' with value 'ok', and 'items_count' with integer 5.",
        temperature=0.1,
    )
    assert isinstance(result, dict)
    assert result.get("status") == "ok"
    assert result.get("items_count") == 5

@pytest.mark.asyncio
async def test_llm_stream_chat_primary():
    messages = [ChatMessage(role=LLMRole.USER, content="Count from 1 to 3 separated by commas.")]
    stream = llm_service.stream_chat(messages=messages, temperature=0.1)
    
    collected_text = ""
    async for chunk in stream:
        if chunk.text:
            collected_text += chunk.text
            
    assert len(collected_text.strip()) > 0
    assert "1" in collected_text and "2" in collected_text and "3" in collected_text

@pytest.mark.asyncio
async def test_llm_fallback_chain_resolution():
    chain = llm_service._get_provider_chain()
    names = [c[0] for c in chain]
    assert names[0] == "qwen"
    assert "deepseek" in names
    assert "gemini" in names
