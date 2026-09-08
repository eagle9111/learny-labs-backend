import re
from typing import Optional

def sanitize_ai_text(text: Optional[str]) -> str:
    """
    Strips internal model reasoning/thinking tokens, XML blocks, hallucinated tool calls,
    and intent tags to ensure clean spoken audio and clean user-visible transcripts.
    """
    if not text:
        return ""
    s = text

    # Strip thinking & reasoning tags (closed or open-ended at end of string)
    s = re.sub(r'<\s*think\b[^>]*>.*?(</\s*think\s*>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r'<\s*thought\b[^>]*>.*?(</\s*thought\s*>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r'<\s*reflection\b[^>]*>.*?(</\s*reflection\s*>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r'\[THINKING\].*?(\[/THINKING\]|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r'\[THOUGHT\].*?(\[/THOUGHT\]|$)', '', s, flags=re.DOTALL | re.IGNORECASE)

    # Strip raw hallucinated <tools>[...]</tools> or <tool_call>...</tool_call> XML tags if they leak into text
    s = re.sub(r'<\s*tools?\b[^>]*>.*?(</\s*tools?\s*>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)
    s = re.sub(r'<\s*tool_call\b[^>]*>.*?(</\s*tool_call\s*>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)

    # Strip inline intent tags if any remain
    s = re.sub(r'<\s*intent\b[^>]*>.*?(</\s*intent\s*>|$)', '', s, flags=re.DOTALL | re.IGNORECASE)

    # Strip leading "Thought: ...", "Thinking Process: ..." if emitted as plain text prefixes
    s = re.sub(r'^(?:thinking\s+process|internal\s+thought|thought):\s*.*?(?:\n\n|\r\n\r\n|$)', '', s, flags=re.DOTALL | re.IGNORECASE)

    # Strip board tags if embedded in transcripts
    s = re.sub(r'\[BOARD(?: ADD)?\][\s\S]*?\[\/BOARD(?: ADD)?\]', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\[\/?BOARD(?: ADD)?\]', '', s, flags=re.IGNORECASE)

    # Strip pseudo call tags
    s = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?>[\s\S]*?(?:<\/\s*call(?::\w+)?\s*>|$)', '', s, flags=re.IGNORECASE)
    s = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?\/>', '', s, flags=re.IGNORECASE)
    s = re.sub(r'<\/?\s*call(?::\w+)?(?:\s+[^>]*)?>', '', s, flags=re.IGNORECASE)

    return s.strip()

def has_unclosed_thinking_tag(text: str) -> bool:
    """
    Returns True if an opening reasoning/thinking/tool tag has started in the text
    buffer but the matching closing tag has not yet arrived.
    """
    if not text:
        return False
    buf_lower = text.lower()
    return (
        ("<think" in buf_lower and "</think>" not in buf_lower) or
        ("<thought" in buf_lower and "</thought>" not in buf_lower) or
        ("<reflection" in buf_lower and "</reflection>" not in buf_lower) or
        ("[thinking" in buf_lower and "[/thinking]" not in buf_lower) or
        ("[thought" in buf_lower and "[/thought]" not in buf_lower) or
        ("<tools" in buf_lower and "</tools>" not in buf_lower) or
        ("<tool_call" in buf_lower and "</tool_call>" not in buf_lower)
    )

def is_internal_system_or_thinking_text(text: Optional[str]) -> bool:
    """
    Checks if a transcript text entry represents an internal system event,
    ping, or thinking/thought chunk that should not be visible to users.
    """
    if not text:
        return False
    t = text.strip()
    return (
        t.startswith("[SESSION_") or
        t.startswith("[SYSTEM") or
        t.startswith("*[System:") or
        t.startswith("[IDLE_PING") or
        t.startswith("[USER_INTERRUPT") or
        t.startswith("[THINKING") or
        t.startswith("[THOUGHT") or
        t.lower().startswith("<think") or
        t.lower().startswith("<thought") or
        t.lower().startswith("<reflection")
    )
