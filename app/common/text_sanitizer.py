import re
from typing import Optional

def sanitize_ai_text(text: Optional[str], strip: bool = True) -> str:
    """
    Strips internal model reasoning/thinking tokens, XML blocks, hallucinated tool calls,
    and intent tags to ensure clean spoken audio and clean user-visible transcripts.
    When strip=False, preserves token-boundary whitespace for streaming chunks.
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

    # Strip code node, simulation, and tool event tags if embedded in transcripts
    s = re.sub(r'\[CODE NODE(?: CREATED)?\][\s\S]*?\[\/CODE NODE(?: CREATED)?\]', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\[\/?CODE NODE(?: CREATED)?\]', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\[SIMULATION(?: CREATED)?\][\s\S]*?\[\/SIMULATION(?: CREATED)?\]', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\[\/?SIMULATION(?: CREATED)?\]', '', s, flags=re.IGNORECASE)
    s = re.sub(r'\[Visual Rendered:[^\]]*\]', '', s, flags=re.IGNORECASE)

    # Strip pseudo call tags
    s = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?>[\s\S]*?(?:<\/\s*call(?::\w+)?\s*>|$)', '', s, flags=re.IGNORECASE)
    s = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?\/>', '', s, flags=re.IGNORECASE)
    s = re.sub(r'<\/?\s*call(?::\w+)?(?:\s+[^>]*)?>', '', s, flags=re.IGNORECASE)

    # Strip <question>...</question>, <section>...</section>, and <topic>...</topic> tags while keeping inner text intact
    s = re.sub(r'<[\s\u061b;،,.\-_/]*\/?[\s\u061b;،,.\-_]*(?:question|section|topic)\b[^>]*>', '', s, flags=re.IGNORECASE)

    # Strip system prompt structure tags if leaked
    s = re.sub(r'<[\s\u061b;،,.\-_/]*\/?[\s\u061b;،,.\-_]*(?:identity|session_state|pedagogy|pipeline|mission|scope|memory|docs|time|voice|tools)\b[^>]*>', '', s, flags=re.IGNORECASE)

    # Replace em-dashes, en-dashes, horizontal bars, and clause-connecting hyphens with natural comma pauses
    # BUT preserve markdown table dividers (e.g. |---|---| or |:---|---:|) and table data rows!
    lines = s.split('\n')
    processed_lines = []
    for line in lines:
        if re.match(r'^\s*\|[-:\s|]+\|\s*$', line) or re.match(r'^\s*\|(?:\s*[^|\n]+\s*\|)+\s*$', line):
            processed_lines.append(line)
        else:
            l = re.sub(r'[\u2013\u2014\u2015\u2012]\s*', ', ', line)
            l = re.sub(r'\s+[-–—]\s+', ', ', l)
            l = re.sub(r'\s*--+\s*', ', ', l)
            l = re.sub(r'(?<=[a-zA-Z])\s*-\s*(?=[a-zA-Z])', ', ', l)
            processed_lines.append(l)
    s = '\n'.join(processed_lines)
    # Clean up duplicate commas or comma before terminal punctuation
    s = re.sub(r',\s*,+', ', ', s)
    s = re.sub(r',\s*([.!?])', r'\1', s)

    # Clean space before apostrophes (e.g. "I 'm" -> "I'm", "we 're" -> "we're", "Let 's" -> "Let's")
    s = re.sub(r'([a-zA-Z0-9])\s+([\'’](?:[a-zA-Z]+|\b))', r'\1\2', s)
    # Fix split brand names (e.g. "Lear ny" -> "Learny")
    s = re.sub(r'\bLear\s+ny\b', 'Learny', s, flags=re.IGNORECASE)
    # Fix space before punctuation (not preceded by table cell pipe)
    s = re.sub(r'(?<!\|)\s+([.,!?:;])', r'\1', s)

    return s.strip() if strip else s

def extract_tagged_question(text: Optional[str], allow_unclosed: bool = False) -> Optional[str]:
    """
    Extracts the direct check question or section topic enclosed in <question>...</question>
    or <section>...</section> tags.
    When allow_unclosed is False (during streaming), strictly requires the closing tag to prevent
    emitting partial token fragments like "What".
    Returns cleaned question or 'Topic: ...' string without tags, or None if no valid tag found.
    """
    if not text:
        return None

    # 1. Closed <question>...</question> tag
    match_q = re.search(r'<[\s\u061b;،,.\-_/]*question\b[^>]*>(.+?)</[\s\u061b;،,.\-_]*question\s*>', text, flags=re.DOTALL | re.IGNORECASE)
    if match_q:
        q = match_q.group(1).strip()
        q = re.sub(r'^["\'`]+|["\'`]+$', '', q).strip()
        q = re.sub(r'^[,\s;:-]+', '', q).strip()
        if len(q) >= 10:
            return q

    # 2. Closed <section>...</section> or <topic>...</topic> tag
    match_sec = re.search(r'<[\s\u061b;،,.\-_]*(?:section|topic)\b[^>]*>(.+?)</[\s\u061b;،,.\-_]*(?:section|topic)\s*>', text, flags=re.DOTALL | re.IGNORECASE)
    if match_sec:
        sec = match_sec.group(1).strip()
        sec = re.sub(r'^["\'`]+|["\'`]+$', '', sec).strip()
        if len(sec) >= 3:
            return f"Topic: {sec}"

    # 3. If allow_unclosed is True (only invoked as a fallback at turn completion)
    if allow_unclosed:
        match_unclosed = re.search(r'<\s*question\b[^>]*>(.+)$', text, flags=re.DOTALL | re.IGNORECASE)
        if match_unclosed:
            q = match_unclosed.group(1).strip()
            q = re.sub(r'^["\'`]+|["\'`]+$', '', q).strip()
            q = re.sub(r'^[,\s;:-]+', '', q).strip()
            # Must be a substantial complete sentence ending in question mark or terminal punctuation
            if len(q) >= 15 and ('?' in q or q.endswith('.')):
                return q

    return None


def strip_duplicate_turn_greetings(text: str) -> str:
    """
    Strips duplicated introductory greeting paragraphs that occur when Gemini
    re-introduces itself across multi-step tool execution loops.
    """
    if not text:
        return ""
    s = text.strip()
    s = re.sub(r'([.!?])([A-Z])', r'\1 \2', s)

    greeting_patterns = [
        r'\bwelcome\b',
        r'\bhello\b',
        r'\bhi\b',
        r'\bi\'m your \w+ tutor\b',
        r'\bi am your \w+ tutor\b',
        r'\bi\'m your tutor\b',
        r'\bi am your tutor\b',
        r'\bbienvenido\b',
        r'\bhola\b',
        r'\bbienvenue\b',
        r'\bbonjour\b',
        r'\bwillkommen\b',
        r'\bhallo\b',
        r'\bأهلاً\b',
        r'\bمرحباً\b',
    ]

    for pattern in greeting_patterns:
        matches = list(re.finditer(pattern, s, flags=re.IGNORECASE))
        if len(matches) > 1:
            second_idx = matches[1].start()
            if second_idx > 30:
                first_part = s[:second_idx].strip()
                if first_part and first_part[-1] in '.!?':
                    return first_part

    return s

def deduplicate_consecutive_sentences(text: str) -> str:
    """
    Deduplicates identical or near-identical sentences in text.
    Eliminates duplicate greetings or re-generated sentences from multi-step tool calls.
    """
    if not text:
        return ""
    sentences = re.findall(r'[^.!?]+(?:[.!?]+(?:\s+|$)|$)', text)
    if not sentences or len(sentences) <= 1:
        return text

    result = []
    seen_normalized = set()
    for s in sentences:
        current = s.strip()
        prev = result[-1].strip() if result else ""
        if prev and current.lower() == prev.lower():
            continue
        norm = re.sub(r'[^\w\s]', '', current.lower()).strip()
        if len(norm) > 15:
            if norm in seen_normalized:
                continue
            seen_normalized.add(norm)
        result.append(s)
    return "".join(result).strip()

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
        t.startswith("[CODE NODE") or
        t.startswith("[SIMULATION") or
        t.startswith("[BOARD") or
        t.startswith("[Visual Rendered:") or
        t.lower().startswith("<think") or
        t.lower().startswith("<thought") or
        t.lower().startswith("<reflection")
    )
