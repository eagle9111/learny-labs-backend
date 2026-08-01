import re
from typing import AsyncGenerator
from app.services.core.tts_service import tts_service
from app.services.agent.streaming.sse_formatter import format_sse

async def process_tts_chunk(
    tts_buffer: str,
    session_lang_code: str,
    gender: str,
    is_final: bool = False
) -> tuple[str, list[str]]:
    """
    Processes the TTS buffer, extracts complete sentences, calls TTS service,
    and returns the remaining buffer along with any SSE audio chunks to yield.
    """
    sse_chunks = []
    
    if is_final:
        # Catch any remaining text in the TTS buffer
        chunk = tts_buffer.strip()
        if chunk:
            audio_content = await tts_service.synthesize(chunk, session_lang_code, gender)
            if audio_content:
                sse_chunks.append(format_sse('audio', audioContent=audio_content))
        return "", sse_chunks

    # If there is an unclosed [BOARD] tag in tts_buffer, wait for [/BOARD] before splitting sentences
    if "[BOARD]" in tts_buffer.upper() and "[/BOARD]" not in tts_buffer.upper():
        return tts_buffer, sse_chunks

    match = re.search(r'([.!?]\s+|\n)', tts_buffer)
    while match:
        split_idx = match.end()
        chunk = tts_buffer[:split_idx].strip()
        tts_buffer = tts_buffer[split_idx:]
        if chunk:
            audio_content = await tts_service.synthesize(chunk, session_lang_code, gender)
            if audio_content:
                sse_chunks.append(format_sse('audio', audioContent=audio_content))
        match = re.search(r'([.!?]\s+|\n)', tts_buffer)

    return tts_buffer, sse_chunks
