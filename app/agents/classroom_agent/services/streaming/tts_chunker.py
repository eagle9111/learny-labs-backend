import re
import asyncio
from typing import AsyncGenerator
from app.shared.services.tts_service import tts_service
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse

def clean_text_for_tts(text: str) -> str:
    """Strips markdown and LaTeX formatting to make speech natural and fluent."""
    if not text:
        return ""
    # Strip markdown links e.g. [text](url) -> text
    t = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # Strip markdown bold/italic/code
    t = re.sub(r'(\*\*|\*|__|_|`|~)', '', t)
    # Strip headers
    t = re.sub(r'^#+\s+', '', t, flags=re.MULTILINE)
    # Heal common OCR word fragmentation artifacts
    t = re.sub(r'\ble\s+ak\s+age\b', 'leakage', t, flags=re.I)
    t = re.sub(r'\bNeut\s+ron\b', 'neutron', t, flags=re.I)
    t = re.sub(r'\bOne\s*-\s*G\s*roup\b', 'One-Group', t, flags=re.I)
    t = re.sub(r'(\b\w+)\s+-\s+(\w+\b)', r'\1-\2', t)
    # Format fractions
    t = re.sub(r'\\d?frac\{([^}]+)\}\{([^}]+)\}', r'\1 over \2', t)
    # Convert common LaTeX Greek letters to spoken words
    t = re.sub(r'\\(alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|chi|psi|omega)\b', r'\1', t, flags=re.IGNORECASE)
    t = re.sub(r'\\(Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega)\b', r'\1', t)
    # Convert unicode Greek characters to spoken words
    greek_map = {
        'δ': ' delta ', 'Δ': ' Delta ', '∇': ' del ', 'Φ': ' Phi ', 'φ': ' phi ',
        'Σ': ' Sigma ', 'σ': ' sigma ', 'ν': ' nu ', 'λ': ' lambda ', 'μ': ' mu ',
        'π': ' pi ', 'θ': ' theta ', 'α': ' alpha ', 'β': ' beta ', 'γ': ' gamma ',
        'ω': ' omega ', 'Ω': ' Omega ', '−': ' minus '
    }
    for g_char, g_word in greek_map.items():
        t = t.replace(g_char, g_word)
    # Format common math symbols
    t = t.replace('\\times', ' times ')
    t = t.replace('\\cdot', ' times ')
    t = t.replace('\\pm', ' plus or minus ')
    t = t.replace('\\approx', ' approximately ')
    t = t.replace('\\infty', ' infinity ')
    t = t.replace('\\nabla', ' del ')
    t = t.replace('\\partial', ' partial ')
    t = t.replace('\\mathcal', '')
    t = t.replace('\\mathbf', '')
    t = t.replace('\\text', '')
    # Replace math operators only when standalone, NOT inside hyphenated English words
    t = re.sub(r'\s*=\s*', ' equals ', t)
    t = re.sub(r'\s*\+\s*', ' plus ', t)
    t = re.sub(r'(?<=\d|\))\s*-\s*(?=\d|\()', ' minus ', t)
    # Convert powers like x^2 -> x squared, x^3 -> x cubed
    t = re.sub(r'\^2\b', ' squared', t)
    t = re.sub(r'\^3\b', ' cubed', t)
    t = re.sub(r'\^(\d+)\b', r' to the power of \1', t)
    # Strip stray math mode symbols and backslashes
    t = re.sub(r'[\$\\]', '', t)
    t = re.sub(r'\{|\}', '', t)
    # Strip hallucinated Gemini tool calls
    t = re.sub(r'call:defaultapi:\S+', '', t)
    t = re.sub(r'manageboard_g\S+', '', t)
    # Normalize punctuation spacing (e.g. " !" -> "!", " ," -> ",")
    t = re.sub(r'\s+([,.:;!?])', r'\1', t)
    # Clean up whitespace
    t = re.sub(r'\s+', ' ', t)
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
