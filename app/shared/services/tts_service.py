import httpx
import re
from app.core.config import get_settings

def clean_markdown_for_tts(text: str) -> str:
    if not text:
        return ""
    # 1. Remove pseudo-XML tool calls like <call:manage_board_grid ...>...</call:manage_board_grid> or <call ...>
    text = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?>[\s\S]*?(?:<\/\s*call(?::\w+)?\s*>|$)', '', text, flags=re.IGNORECASE)
    text = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?\/>', '', text, flags=re.IGNORECASE)
    text = re.sub(r'<\/?\s*call(?::\w+)?(?:\s+[^>]*)?>', '', text, flags=re.IGNORECASE)
    # 2. Remove board tags completely ([BOARD]...[/BOARD]) or any partial tags
    text = re.sub(r'\[BOARD\][\s\S]*?\[\/BOARD\]', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\[/?BOARD\]', '', text, flags=re.IGNORECASE)
    # 3. Remove HTML tags
    text = re.sub(r'<[^>]+>', '', text)
    # 4. Remove image links ![alt](url) -> ""
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', '', text)
    # 5. Replace markdown links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # 6. Remove blockquotes, headers, list markers
    text = re.sub(r'^\s*>\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*#+\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    # 7. Heal common OCR word fragmentation artifacts
    text = re.sub(r'\ble\s+ak\s+age\b', 'leakage', text, flags=re.I)
    text = re.sub(r'\bNeut\s+ron\b', 'neutron', text, flags=re.I)
    text = re.sub(r'\bOne\s*-\s*G\s*roup\b', 'One-Group', text, flags=re.I)
    text = re.sub(r'(\b\w+)\s+-\s+(\w+\b)', r'\1-\2', text)
    # 8. Convert LaTeX fractions and common math symbols to spoken words
    text = re.sub(r'\\d?frac\{([^}]+)\}\{([^}]+)\}', r'\1 over \2', text)
    text = re.sub(r'\\(alpha|beta|gamma|delta|epsilon|zeta|eta|theta|iota|kappa|lambda|mu|nu|xi|pi|rho|sigma|tau|upsilon|phi|chi|psi|omega)\b', r'\1', text, flags=re.IGNORECASE)
    text = re.sub(r'\\(Gamma|Delta|Theta|Lambda|Xi|Pi|Sigma|Upsilon|Phi|Psi|Omega)\b', r'\1', text)
    greek_map = {
        'δ': ' delta ', 'Δ': ' Delta ', '∇': ' del ', 'Φ': ' Phi ', 'φ': ' phi ',
        'Σ': ' Sigma ', 'σ': ' sigma ', 'ν': ' nu ', 'λ': ' lambda ', 'μ': ' mu ',
        'π': ' pi ', 'θ': ' theta ', 'α': ' alpha ', 'β': ' beta ', 'γ': ' gamma ',
        'ω': ' omega ', 'Ω': ' Omega ', '−': ' minus '
    }
    for g_char, g_word in greek_map.items():
        text = text.replace(g_char, g_word)
    text = text.replace('\\times', ' times ')
    text = text.replace('\\cdot', ' times ')
    text = text.replace('\\pm', ' plus or minus ')
    text = text.replace('\\approx', ' approximately ')
    text = text.replace('\\infty', ' infinity ')
    text = text.replace('\\nabla', ' del ')
    text = text.replace('\\partial', ' partial ')
    text = text.replace('\\mathcal', '')
    text = text.replace('\\mathbf', '')
    text = text.replace('\\text', '')
    text = re.sub(r'\s*=\s*', ' equals ', text)
    text = re.sub(r'\s*\+\s*', ' plus ', text)
    text = re.sub(r'(?<=\d|\))\s*-\s*(?=\d|\()', ' minus ', text)
    text = re.sub(r'\^2\b', ' squared', text)
    text = re.sub(r'\^3\b', ' cubed', text)
    text = re.sub(r'\^(\d+)\b', r' to the power of \1', text)
    # 9. Remove all asterisks, hashes, backticks, underscores, tildes unconditionally
    text = re.sub(r'[*_~`#\$\\]', '', text)
    text = re.sub(r'\{|\}', '', text)
    text = re.sub(r'\s+([,.:;!?])', r'\1', text)
    # 10. Clean up extra whitespace
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

class TTSService:
    def __init__(self):
        import os
        self.active_tasks = 0
        # Scale local TTS concurrency with CPU cores to maximize throughput
        self.MAX_CONCURRENT_TASKS = max(4, (os.cpu_count() or 4) * 2)
        self.voices = {} # Cache loaded PiperVoice instances

    async def synthesize(self, text: str, language_code: str = "en-US", gender: str | None = None) -> str | None:
        text = clean_markdown_for_tts(text)
        if not text:
            return None

        # Queue checking with retry logic (wait up to 2 seconds)
        import asyncio
        import time
        import logging
        import edge_tts
        import io
        import base64
        import os
        
        start_time = time.time()
        while self.active_tasks >= self.MAX_CONCURRENT_TASKS:
            if time.time() - start_time > 2.0:
                logging.getLogger(__name__).warning("[TTSService] TTS Queue full for >2s, triggering fallback to Web TTS.")
                return "FALLBACK_TO_WEB_TTS"
            await asyncio.sleep(0.1)

        self.active_tasks += 1
        try:
            lang = language_code.split("-")[0].lower()
            
            # Map index 0 default voice for each language
            lang_default_voices = {
                "en": "en_US-kusal-medium",
                "es": "es_ES-carlfm-x_low",
                "fr": "fr_FR-gilles-low",
                "de": "de_DE-thorsten-medium",
                "ar": "ar-SA-HamedNeural",
            }
            default_voice_id = lang_default_voices.get(lang, "en_US-kusal-medium")

            # Resolve voice_id: if gender is None or legacy ("MALE", "FEMALE", "en_us_male"), use default_voice_id
            voice_id = gender if (gender and gender not in ("MALE", "FEMALE", "en_us_male")) else default_voice_id

            # If it's an edge-tts voice (contains Neural), use Edge TTS
            if "Neural" in voice_id:
                tts_text = text
                
                # Apply Arabic Tashkeel for better Neural Voice pronunciation
                if lang == "ar":
                    try:
                        import mishkal.tashkeel
                        vocalizer = mishkal.tashkeel.TashkeelClass()
                        tts_text = vocalizer.tashkeel(tts_text)
                    except ImportError:
                        pass
                        
                communicate = edge_tts.Communicate(str(tts_text), voice_id, rate="-4%")
                audio_data = b""
                async for chunk in communicate.stream():
                    if chunk.get("type") == "audio" and "data" in chunk:
                        audio_data += chunk["data"]  # type: ignore

                if not audio_data:
                    logging.getLogger(__name__).warning(f"[TTSService] ⚠️ Edge-TTS returned no audio data. Triggering fallback to Web Speech API.")
                    return "FALLBACK_TO_WEB_TTS"
                logging.getLogger(__name__).info(f"[TTSService] 🌐 Synthesized using Edge-TTS: voice={voice_id} ({len(text)} chars)")
                return base64.b64encode(audio_data).decode("utf-8")
                
            # Otherwise, use local Piper models
            import wave
            
            onnx_path = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../models/piper/{voice_id}.onnx"))
            
            if not os.path.exists(onnx_path):
                voice_id = default_voice_id
                onnx_path = os.path.abspath(os.path.join(os.path.dirname(__file__), f"../../../models/piper/{voice_id}.onnx"))
            
            if not os.path.exists(onnx_path):
                logging.getLogger(__name__).warning(f"[TTSService] ⚠️ Piper model not found locally: {onnx_path}. Triggering fallback to Web Speech API.")
                return "FALLBACK_TO_WEB_TTS"
                
            def run_piper_sync():
                from piper import PiperVoice
                
                tts_text = text
                
                if onnx_path not in self.voices:
                    self.voices[onnx_path] = PiperVoice.load(onnx_path)
                
                voice = self.voices[onnx_path]
                
                wav_io = io.BytesIO()
                with wave.open(wav_io, "wb") as wav_file:
                    voice.synthesize_wav(tts_text, wav_file)
                return base64.b64encode(wav_io.getvalue()).decode("utf-8")

            # Run synchronous Piper inference in a thread to not block the async event loop
            b64_audio = await asyncio.to_thread(run_piper_sync)
            logging.getLogger(__name__).info(f"[TTSService] 🎙️ Synthesized using local Piper model: voice={voice_id} ({len(text)} chars)")
            return b64_audio
            
        except Exception as err:
            logging.getLogger(__name__).error(f"[TTSService] Exception during TTS synthesis: {err}")
            return "FALLBACK_TO_WEB_TTS"
        finally:
            self.active_tasks -= 1

    async def close(self):
        self.voices.clear()

tts_service = TTSService()
