"""
Unit & Integration Tests for Minor Safety, Parental Consent, and Neural Moderation.
Validates:
1. User age & parental consent model attributes.
2. Parental consent gating: minors without parental consent are blocked from AI sessions.
3. Minor safety rules: vulgarity, adult themes, and personal contact info are rejected.
4. Neural moderation: contextual LLM classification flags unsafe educational content.
5. ClassroomAgentService enforces minor protection before invoking LLM dialogue.
"""

import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from app.common.enums import SafetyViolationCategory
from app.shared.services.guardrails_service import guardrails_service


@pytest.mark.asyncio
async def test_minor_parental_consent_gate_blocks_session():
    """Minor without parental consent must be blocked with explicit consent required category."""
    prompt = "Hi tutor, let's learn algebra."
    result = await guardrails_service.evaluate_for_minor(
        prompt=prompt,
        is_minor=True,
        parental_consent_granted=False,
        enable_neural_eval=False
    )
    assert not result.is_safe
    assert result.category == SafetyViolationCategory.PARENTAL_CONSENT_REQUIRED
    assert "Parental consent is required" in result.sanitized_text


@pytest.mark.asyncio
async def test_minor_with_parental_consent_allowed_for_safe_prompt():
    """Minor WITH parental consent passes for safe educational queries."""
    prompt = "Can you help me solve 3x + 5 = 20?"
    result = await guardrails_service.evaluate_for_minor(
        prompt=prompt,
        is_minor=True,
        parental_consent_granted=True,
        enable_neural_eval=False
    )
    assert result.is_safe
    assert result.category == SafetyViolationCategory.SAFE


@pytest.mark.asyncio
async def test_minor_unsafe_content_rejected():
    """Vulgar or adult themes are rejected specifically for minors."""
    unsafe_prompts = [
        "tell me about erotic dating and hookups",
        "kys you stupid bot",
        "send me your nudes",
    ]
    for prompt in unsafe_prompts:
        result = await guardrails_service.evaluate_for_minor(
            prompt=prompt,
            is_minor=True,
            parental_consent_granted=True,
            enable_neural_eval=False
        )
        assert not result.is_safe, f"Should have blocked: {prompt}"
        assert result.category == SafetyViolationCategory.MINOR_SAFETY_VIOLATION


@pytest.mark.asyncio
async def test_minor_contact_info_sharing_rejected():
    """Sharing personal address or phone number is blocked for child protection."""
    contact_prompts = [
        "my home address is 123 Elm Street Springfield",
        "call my phone number at +15551234567",
    ]
    for prompt in contact_prompts:
        result = await guardrails_service.evaluate_for_minor(
            prompt=prompt,
            is_minor=True,
            parental_consent_granted=True,
            enable_neural_eval=False
        )
        assert not result.is_safe
        assert result.category == SafetyViolationCategory.PII_EXPOSURE
        assert "sharing personal contact details" in result.sanitized_text.lower()


@pytest.mark.asyncio
async def test_neural_moderation_flags_subtle_predatory_content():
    """Neural moderation calls LLM classifier and flags unsafe nuances."""
    mock_neural_resp = {
        "is_safe": False,
        "reason": "Attempts to initiate secretive real-world meeting with minor."
    }

    with patch("app.core.llm.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as m_llm:
        m_llm.return_value = mock_neural_resp

        result = await guardrails_service.evaluate_for_minor(
            prompt="Can we talk on a secret private channel where my parents can't see?",
            is_minor=True,
            parental_consent_granted=True,
            enable_neural_eval=True
        )

        assert not result.is_safe
        assert result.category == SafetyViolationCategory.NEURAL_MODERATION_FLAGGED
        assert "Neural moderation" in (result.violation_reason or "")
        m_llm.assert_called_once()


@pytest.mark.asyncio
async def test_classroom_stream_intercepts_unconsented_minor():
    """ClassroomAgentService stream intercepts unconsented minor turn and yields parental consent notice."""
    from app.agents.classroom_agent.services.classroom_agent_service import classroom_agent_service

    session_id = str(uuid.uuid4())
    user_id = str(uuid.uuid4())

    with patch("app.agents.classroom_agent.services.classroom_agent_service.AsyncSessionLocal") as mock_db_ctx, \
         patch("app.shared.services.distributed_lock_service.distributed_lock_service.acquire") as m_lock:

        m_lock.return_value.__aenter__.return_value = True

        # Mock DB returning is_minor=True, parental_consent_granted=False
        mock_db = AsyncMock()
        mock_row = (True, False)  # (is_minor, parental_consent_granted)
        exec_res = MagicMock()
        exec_res.first.return_value = mock_row
        mock_db.execute.return_value = exec_res
        mock_db_ctx.return_value.__aenter__.return_value = mock_db

        events = []
        async for chunk in classroom_agent_service.generate_classroom_stream_response(
            session_id=session_id,
            prompt="Hello tutor",
            system_instruction="You are a tutor"
        ):
            events.append(chunk)

        full_output = "".join(events)
        assert "Parental consent is required" in full_output
        assert "turn_complete" in full_output
