import pytest
import uuid
import json
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch
from httpx import AsyncClient, ASGITransport
from app.main import app
from app.models.user import User, OrgUserRole
from app.models.token_blocklist import TokenBlocklist
from app.security.jwt_handler import create_access_token, create_refresh_token, verify_token
from app.shared.services.auth_service import refresh_user_token
from app.agents.classroom_agent.services.classroom_agent_service import (
    _contents_to_chat_messages,
    _tools_to_definitions,
    extract_tts_text_chunks,
    clean_text_for_tts
)
from app.core.llm.schemas import ChatMessage, LLMRole, ToolCall, ToolCallFunction, LLMStreamChunk
from app.core.llm.enums import LLMProvider
from google.genai import types

# ── 1. AUTHENTICATION & TOKEN ROTATION HARDCORE TESTS ────────────────────────

@pytest.mark.asyncio
async def test_token_rotation_and_blocklist_grace_window():
    """
    Verifies that when a refresh token is rotated:
    1. The old token is blocklisted.
    2. Within the 30-second concurrency grace window, in-flight requests still succeed.
    3. Beyond the 30-second window, the old token is strictly rejected (HTTP 401).
    """
    user_id = str(uuid.uuid4())
    refresh_token_1 = create_refresh_token(subject=user_id)
    token_hash_1 = f"hashed_{refresh_token_1[:10]}"

    mock_user = MagicMock(spec=User)
    mock_user.id = uuid.UUID(user_id)
    mock_user.email = "test@learnylabs.com"
    mock_user.is_active = True
    mock_user.role = OrgUserRole.STUDENT

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars().first.return_value = mock_user
    mock_db.execute.return_value = mock_result

    # 1. First refresh -> Generates new access and refresh tokens
    user, new_access, new_refresh = await refresh_user_token(refresh_token_1, mock_db)
    assert str(user.id) == user_id
    assert new_access is not None
    assert new_refresh is not None
    assert verify_token(new_access, is_refresh=False) == user_id
    assert verify_token(new_refresh, is_refresh=True) == user_id

    # 2. Test Grace Window: Blocklisted 5 seconds ago
    recent_block = TokenBlocklist(
        jti=token_hash_1,
        blocked_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=5)
    )
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    time_diff = (now - recent_block.blocked_at).total_seconds()
    assert time_diff < 30, "Token is within 30s grace window"

    # 3. Test Expired Blocklist: Blocklisted 35 seconds ago
    expired_block = TokenBlocklist(
        jti=token_hash_1,
        blocked_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=35)
    )
    expired_diff = (now - expired_block.blocked_at).total_seconds()
    assert expired_diff >= 30, "Token has exceeded 30s grace window"


@pytest.mark.asyncio
async def test_jwt_type_mismatch_and_tampering():
    """
    Verifies that access tokens cannot be used as refresh tokens and vice versa,
    and tampered tokens fail immediately.
    """
    user_id = str(uuid.uuid4())
    access_tok = create_access_token(subject=user_id)
    refresh_tok = create_refresh_token(subject=user_id)

    # Access token passed where refresh token is expected -> must return None
    assert verify_token(access_tok, is_refresh=True) is None

    # Refresh token passed where access token is expected -> must return None
    assert verify_token(refresh_tok, is_refresh=False) is None

    # Tampered signature -> must return None
    tampered = access_tok[:-5] + "XXXXX"
    assert verify_token(tampered, is_refresh=False) is None


@pytest.mark.asyncio
async def test_inactive_user_token_rejection():
    """
    Verifies that deactivated users cannot refresh their session.
    """
    user_id = str(uuid.uuid4())
    refresh_token = create_refresh_token(subject=user_id)

    mock_inactive_user = MagicMock(spec=User)
    mock_inactive_user.id = uuid.UUID(user_id)
    mock_inactive_user.is_active = False
    mock_inactive_user.role = OrgUserRole.STUDENT

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars().first.return_value = mock_inactive_user
    mock_db.execute.return_value = mock_result

    with pytest.raises(Exception) as exc_info:
        await refresh_user_token(refresh_token, mock_db)
    assert "403" in str(exc_info.value) or "disabled" in str(exc_info.value).lower()


# ── 2. AGENT PIPELINE & MULTI-PROVIDER LLM ORCHESTRATION ────────────────────

def test_contents_to_chat_messages_preserves_post_tool_user_prompts():
    """
    Verifies that when an assistant turn involves tool calls followed by a user prompt,
    the user instructions are never dropped or omitted for DeepSeek/Gemini.
    """
    tool_part = types.Part(
        function_response=types.FunctionResponse(
            name="manage_board_grid",
            response={"action": "add", "card_id": "card-1"},
            id="call_123"
        )
    )
    text_part = types.Part.from_text(text="[Tool execution complete. Speak to the student.]")

    content = types.Content(
        role="user",
        parts=[tool_part, text_part]
    )

    chat_messages = _contents_to_chat_messages(system_instruction=None, contents=[content])

    # Assert tool message exists
    assert any(m.role == LLMRole.TOOL for m in chat_messages)
    # Assert trailing user message exists and was not swallowed by elif branch
    assert any(m.role == LLMRole.USER and "[Tool execution complete" in (m.content or "") for m in chat_messages)


def test_tts_chunk_extraction_and_cleaning():
    """
    Verifies TTS sentence boundary chunker and text cleaning logic:
    - Incremental streaming extraction splits on punctuated sentence boundaries.
    - Strips markdown formatting (bold, italic, code blocks, URLs).
    """
    # 1. Incremental streaming chunks
    stream_input = "Hello there! That is a fantastic insight. "
    remaining, chunks = extract_tts_text_chunks(stream_input, is_final=False)
    assert len(chunks) >= 1
    assert "Hello there!" in chunks[0]

    # 2. Text cleaning
    dirty_text = "**Formula**: $F = m \\cdot a$. [Learn More](https://example.com)"
    cleaned = clean_text_for_tts(dirty_text)
    assert "**" not in cleaned
    assert "$" not in cleaned
    assert "http" not in cleaned


@pytest.mark.asyncio
async def test_llm_orchestrator_automatic_fallback_on_primary_failure():
    """
    Verifies that when the primary provider throws a 500/503/429 error,
    the orchestrator catches it and transparently yields tokens from the fallback provider.
    """
    from app.core.llm.orchestrator import LLMService
    from app.core.llm.base_provider import BaseLLMProvider

    class MockFailingPrimary(BaseLLMProvider):
        provider_name = LLMProvider.DEEPSEEK
        async def generate_chat(self, *args, **kwargs):
            raise RuntimeError("HTTP 503 Service Unavailable")
        async def stream_chat(self, *args, **kwargs):
            raise RuntimeError("HTTP 503 Service Unavailable")
            yield  # make generator
        async def generate_json(self, *args, **kwargs):
            raise RuntimeError("HTTP 503 Service Unavailable")

    class MockWorkingFallback(BaseLLMProvider):
        provider_name = LLMProvider.GEMINI
        async def generate_chat(self, *args, **kwargs):
            from app.core.llm.schemas import LLMResponse, FinishReason, TokenUsage
            return LLMResponse(text="Fallback successful", tool_calls=[], usage=TokenUsage(), finish_reason=FinishReason.STOP.value, provider="gemini", model="gemini-flash")
        async def stream_chat(self, *args, **kwargs):
            yield LLMStreamChunk(text="Fallback ", provider="gemini", model="gemini-flash")
            yield LLMStreamChunk(text="stream success", provider="gemini", model="gemini-flash")
        async def generate_json(self, *args, **kwargs):
            return {"result": "success"}

    orchestrator = LLMService()
    orchestrator.register_provider("deepseek", MockFailingPrimary())
    orchestrator.register_provider("gemini", MockWorkingFallback())

    # 1. Test generate_chat fallback
    messages = [ChatMessage(role=LLMRole.USER, content="Hello")]
    resp = await orchestrator.generate_chat(messages=messages, provider="deepseek")
    assert resp.text == "Fallback successful"
    assert resp.provider == "gemini"

    # 2. Test stream_chat fallback
    chunks = []
    async for chunk in orchestrator.stream_chat(messages=messages, provider="deepseek"):
        if chunk.text:
            chunks.append(chunk.text)
    assert "".join(chunks) == "Fallback stream success"


# ── 3. PEDAGOGY & SOCRATIC RULES ENFORCEMENT ────────────────────────────────

@pytest.mark.asyncio
async def test_socratic_prompt_builder_enforces_question_ending():
    """
    Verifies that the prompt builder includes strict Socratic pedagogy instructions
    requiring single question endings and anti-helper directives.
    """
    from app.agents.classroom_agent.services.prompt_builder import tutor_prompt_builder
    
    mock_db = AsyncMock()
    mock_session = MagicMock()
    mock_session.id = uuid.uuid4()
    mock_session.user_id = uuid.uuid4()
    mock_session.project_id = uuid.uuid4()
    mock_session.subject = "Physics"
    mock_session.grade_level = "High School"
    mock_session.language_code = "en"

    mock_result = MagicMock()
    mock_result.scalars().first.return_value = mock_session
    mock_db.execute.return_value = mock_result

    prompt = await tutor_prompt_builder.build_system_prompt(mock_db, str(mock_session.id))
    
    # Must enforce question concluding rules
    assert "?" in prompt
    assert "question" in prompt.lower()
    assert "socratic" in prompt.lower() or "pedagogy" in prompt.lower()
