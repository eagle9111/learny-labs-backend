import re
import asyncio
from typing import AsyncGenerator
from app.shared.services.tts_service import tts_service
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse

def clean_text_for_tts(text: str) -> str:
    """Strips markdown and LaTeX formatting to make speech natural."""
    # Strip markdown bold/italic
    t = re.sub(r'(\*\*|\*|__|_)', '', text)
    # Strip headers
    t = re.sub(r'^#+\s+', '', t, flags=re.MULTILINE)
    # Format fractions
    t = re.sub(r'\\frac\{([^}]+)\}\{([^}]+)\}', r'\1 over \2', t)
    # Format common math symbols
    t = t.replace('\\times', 'times')
    t = t.replace('=', 'equals')
    t = t.replace('+', 'plus')
    t = t.replace('-', 'minus')
    # Strip stray math mode symbols
    t = re.sub(r'[\$\\]', '', t)
    t = re.sub(r'\{|\}', '', t)
    # Strip hallucinated Gemini tool calls
    t = re.sub(r'call:defaultapi:\S+', '', t)
    t = re.sub(r'manageboard_g\S+', '', t)
    return t.strip()

def extract_tts_text_chunks(
    tts_buffer: str,
    is_final: bool = False
) -> tuple[str, list[str]]:
    """
    Extracts complete text sentences/chunks ready for TTS synthesis from the buffer.
    Avoids micro-chunks (less than 35 characters unless punctuated) and respects unclosed [BOARD] tags.
    Returns (remaining_buffer, list_of_ready_text_strings).
    """
    text_chunks = []
    
    if is_final:
        chunk = tts_buffer.strip()
        if chunk:
            text_chunks.append(chunk)
        return "", text_chunks

    # If there is an unclosed [BOARD] tag in tts_buffer, wait for [/BOARD] before splitting sentences
    if "[BOARD]" in tts_buffer.upper() and "[/BOARD]" not in tts_buffer.upper():
        return tts_buffer, text_chunks

    pattern = r'([.!?](\s+|\n)|(?:\n\s*\n))'
    match = re.search(pattern, tts_buffer)
    
    while match:
        split_idx = match.end()
        chunk = tts_buffer[:split_idx].strip()
        
        # If chunk is too short (< 35 chars) and doesn't end with strong sentence punctuation, wait for more text
        if len(chunk) < 35 and not (chunk and chunk[-1] in '.!?'):
            break

        tts_buffer = tts_buffer[split_idx:]
        if chunk:
            text_chunks.append(chunk)
        match = re.search(pattern, tts_buffer)

    return tts_buffer, text_chunks


async def process_tts_chunk(
    tts_buffer: str,
    session_lang_code: str,
    gender: str,
    is_final: bool = False
) -> tuple[str, list[str]]:
    """
    Processes the TTS buffer, extracts complete sentences, calls TTS service concurrently,
    and returns the remaining buffer along with any SSE audio chunks to yield.
    """
    remaining_buffer, text_chunks = extract_tts_text_chunks(tts_buffer, is_final=is_final)
    if not text_chunks:
        return remaining_buffer, []

    # Synthesize all ready chunks concurrently
    tasks = [tts_service.synthesize(clean_text_for_tts(chunk), session_lang_code, gender) for chunk in text_chunks]
    audio_results = await asyncio.gather(*tasks)

    sse_chunks = []
    for audio_content in audio_results:
        if audio_content:
            sse_chunks.append(format_sse('audio', audioContent=audio_content))

    return remaining_buffer, sse_chunks
