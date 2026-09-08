import pytest
from app.common.text_sanitizer import (
    sanitize_ai_text,
    has_unclosed_thinking_tag,
    is_internal_system_or_thinking_text,
)

def test_sanitize_ai_text_removes_think_tags():
    raw = "<think>Let me break down how to explain velocity.</think>Velocity is how fast you are moving in a specific direction."
    assert sanitize_ai_text(raw) == "Velocity is how fast you are moving in a specific direction."

def test_sanitize_ai_text_removes_thought_tags():
    raw = "<thought>\nI should ask a check question.\n</thought>\nWhat happens to the speed when friction increases?"
    assert sanitize_ai_text(raw) == "What happens to the speed when friction increases?"

def test_sanitize_ai_text_removes_reflection_and_intent():
    raw = "<reflection>Check if the user understood.</reflection><intent>{\"action\":\"none\"}</intent>Great job! Let's continue."
    assert sanitize_ai_text(raw) == "Great job! Let's continue."

def test_sanitize_ai_text_removes_bracket_thinking():
    raw = "[THINKING]Internal chain of thought[/THINKING]Here is the explanation for you."
    assert sanitize_ai_text(raw) == "Here is the explanation for you."

def test_sanitize_ai_text_removes_unclosed_think_at_end():
    raw = "Here is the start of an explanation.<think>Wait, let me rethink that"
    assert sanitize_ai_text(raw) == "Here is the start of an explanation."

def test_sanitize_ai_text_removes_tool_hallucinations():
    raw = "<tools>[{\"name\":\"call_1\"}]</tools>Let's look at the triangle on the board."
    assert sanitize_ai_text(raw) == "Let's look at the triangle on the board."

def test_has_unclosed_thinking_tag():
    assert has_unclosed_thinking_tag("<think>Analyzing user question...") is True
    assert has_unclosed_thinking_tag("<thought>Reasoning...") is True
    assert has_unclosed_thinking_tag("[thinking]Internal...") is True
    assert has_unclosed_thinking_tag("<think>Done</think>") is False
    assert has_unclosed_thinking_tag("Normal spoken text") is False

def test_is_internal_system_or_thinking_text():
    assert is_internal_system_or_thinking_text("[SESSION_START]") is True
    assert is_internal_system_or_thinking_text("[SYSTEM EVENT]") is True
    assert is_internal_system_or_thinking_text("[THINKING]") is True
    assert is_internal_system_or_thinking_text("<think>reasoning") is True
    assert is_internal_system_or_thinking_text("<thought>reasoning") is True
    assert is_internal_system_or_thinking_text("Hello there! How can I help you today?") is False

def test_sanitize_ai_text_preserves_whitespace_when_strip_false():
    chunk1 = "Let"
    chunk2 = " me"
    chunk3 = " check"
    assert sanitize_ai_text(chunk1, strip=False) == "Let"
    assert sanitize_ai_text(chunk2, strip=False) == " me"
    assert sanitize_ai_text(chunk3, strip=False) == " check"
    combined = "".join([
        sanitize_ai_text(chunk1, strip=False),
        sanitize_ai_text(chunk2, strip=False),
        sanitize_ai_text(chunk3, strip=False),
    ])
    assert combined == "Let me check"

def test_sanitize_ai_text_fixes_apostrophes_and_brand():
    raw = "Welcome! I 'm your Lear ny Labs tutor. Today we 're exploring physics. Let 's start !"
    cleaned = sanitize_ai_text(raw)
    assert cleaned == "Welcome! I'm your Learny Labs tutor. Today we're exploring physics. Let's start!"

def test_strip_duplicate_turn_greetings():
    from app.common.text_sanitizer import strip_duplicate_turn_greetings
    duplicated = (
        "Welcome! I'm your Learny Labs tutor. Today we're exploring physics simulations — what they are and why we build them. "
        "Let's start simple: what do you think a physics simulation actually does? "
        "Welcome! I'm your Learny Labs tutor, and today we're diving into physics simulations. So, what do you think a physics simulation actually does?"
    )
    result = strip_duplicate_turn_greetings(duplicated)
    assert result == (
        "Welcome! I'm your Learny Labs tutor. Today we're exploring physics simulations — what they are and why we build them. "
        "Let's start simple: what do you think a physics simulation actually does?"
    )

