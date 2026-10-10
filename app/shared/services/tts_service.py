import httpx
import re
import asyncio
import time
import logging
import io
import base64
import os
import wave
import hashlib
import threading
from collections import defaultdict
from app.core.config import get_settings
from app.shared.services.cache_service import cache_service

logger = logging.getLogger("learny.tts")

def clean_markdown_for_tts(text: str) -> str:
    if not text:
        return ""
    # 1. Remove pseudo-XML tool calls and inline intent/tool blocks with space (prevents glued sentences)
    text = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?>[\s\S]*?(?:<\/\s*call(?::\w+)?\s*>|$)', ' ', text, flags=re.IGNORECASE)
    text = re.sub(r'<\s*call(?::\w+)?(?:\s+[^>]*)?\/>', ' ', text, flags=re.IGNORECASE)
    text = re.sub(r'<\/?\s*call(?::\w+)?(?:\s+[^>]*)?>', ' ', text, flags=re.IGNORECASE)
    text = re.sub(r'<\s*intent\b[^>]*>.*?(</\s*intent\s*>|$)', ' ', text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<\s*tools?\b[^>]*>.*?(</\s*tools?\s*>|$)', ' ', text, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r'<\s*tool_call\b[^>]*>.*?(</\s*tool_call\s*>|$)', ' ', text, flags=re.DOTALL | re.IGNORECASE)
    # 2. Remove board tags completely ([BOARD]...[/BOARD]) or unclosed tags ([BOARD]...$)
    text = re.sub(r'\[BOARD\][\s\S]*?(?:\[\/BOARD\]|$)', ' ', text, flags=re.IGNORECASE)
    text = re.sub(r'\[/?BOARD\]', ' ', text, flags=re.IGNORECASE)
    # 3. Remove markdown code blocks completely (TTS should not read raw code)
    text = re.sub(r'```[\s\S]*?```', ' ', text)
    # 3.1 Remove markdown tables (| col1 | col2 |) completely from spoken TTS
    text = re.sub(r'(\|(?:\s*[^|\n]+\s*\|){2,})', ' ', text)
    text = re.sub(r'(?:^\s*\|[^\n]+\|\s*$\n?)+', ' ', text, flags=re.MULTILINE)
    # 3.2 Remove raw JSON blocks or stringified dicts so TTS never speaks JSON syntax
    text = re.sub(r'\{[^{}]*"(?:question|options|text|title|prompt|id)"[^{}]*\}', ' ', text)
    text = re.sub(r'\{(?:[^{}]*|\{[^{}]*\})*\}', ' ', text)
    # 3.3 Remove inline code completely if it's very symbol-heavy, but usually stripping backticks is enough.
    # 4. Remove image links ![alt](url) -> ""
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', ' ', text)
    # 5. Replace markdown links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # 6. Remove bare URLs and relative API endpoints so they are never read out character-by-character
    text = re.sub(r'https?://\S+|www\.\S+|/(?:api/v\d+|documents)/[^\s)]+', ' ', text, flags=re.IGNORECASE)
    # 6.1 Remove UUIDs or long hexadecimal hashes that could cause massive TTS lag
    text = re.sub(r'\b[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{8,12}\b', ' ', text)
    text = re.sub(r'\b[0-9a-fA-F]{24,36}\b', ' ', text)
    # 7. Remove HTML tags
    text = re.sub(r'<[^>]+>', ' ', text)

    # 7.1 Strip common programming symbols to prevent weird TTS reading
    text = re.sub(r'->|=>|<-|←|→|//|/\*|\*/|==|!=|>=|<=', ' ', text)
    # 7. Strip common file extensions so Piper doesn'\''t pronounce "dot png", "dot pdf", etc.
    text = re.sub(r'\.(png|jpg|jpeg|gif|webp|svg|pdf|txt|md|json|py|js|ts|tsx|html|css|mp3|wav|mp4)\b', '', text, flags=re.IGNORECASE)
    # 8. Convert ellipses to natural comma pause instead of silence or dot
    text = re.sub(r'\.{2,}', ', ', text)
    # 9. Fix glued sentence boundaries and punctuation (e.g., "you.Let" -> "you. Let", "1.First" -> "1. First")
    text = re.sub(r'([a-zA-Z\u0600-\u06FF])\.([a-zA-Z\u0600-\u06FF])', r'\1. \2', text)
    text = re.sub(r'([a-zA-Z\u0600-\u06FF])!([a-zA-Z\u0600-\u06FF])', r'\1! \2', text)
    text = re.sub(r'([a-zA-Z\u0600-\u06FF])\?([a-zA-Z\u0600-\u06FF])', r'\1? \2', text)
    text = re.sub(r'([a-zA-Z\u0600-\u06FF]),([a-zA-Z\u0600-\u06FF])', r'\1, \2', text)
    text = re.sub(r'(\d+)\.([a-zA-Z\u0600-\u06FF])', r'\1. \2', text)
    # 10. Replace slashes between words to prevent Piper reading "slash"
    text = re.sub(r'\band/or\b', 'and or', text, flags=re.IGNORECASE)
    text = re.sub(r'(?<=[a-zA-Z])\s*/\s*(?=[a-zA-Z])', ' or ', text)
    # 11. Remove bullet points, blockquotes, headers, list markers, and dashes
    text = re.sub(r'[\u2022\u2023\u25E6\u2043\u2219\u00B7\u25AA\u25AB\u25CF\u25CB\u25A0\u25A1]', ' ', text)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'[\u2013\u2014\u2015\u2012]\s*', ', ', text)
    text = re.sub(r'\s+[-–—]\s+', ', ', text)
    text = re.sub(r'\s*--+\s*', ', ', text)
    text = re.sub(r'(?<=[a-zA-Z])\s*-\s*(?=[a-zA-Z])', ', ', text)
    text = re.sub(r'^\s*>\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*#+\s+', '', text, flags=re.MULTILINE)
    # 12. Heal common OCR word fragmentation artifacts
    text = re.sub(r'\ble\s+ak\s+age\b', 'leakage', text, flags=re.I)
    text = re.sub(r'\bNeut\s+ron\b', 'neutron', text, flags=re.I)
    text = re.sub(r'\bOne\s*-\s*G\s*roup\b', 'One Group', text, flags=re.I)
    # Clean duplicate commas or comma before sentence ending
    text = re.sub(r',\s*,+', ', ', text)
    text = re.sub(r',\s*([.!?])', r'\1', text)
    # 13. Convert LaTeX fractions and common math symbols to spoken words
    # Reduce nested fractions from the innermost braces outwards; a single regex pass
    # used to leave raw command names and glued numbers in complex fractions.
    for _ in range(16):
        text, count = re.subn(r'\\[dt]?frac\{([^{}]+)\}\{([^{}]+)\}', r'\1 over \2', text)
        if not count:
            break
    text = re.sub(r'\\(?:left|right)\b', '', text)
    text = re.sub(r'\\sqrt\{([^{}]+)\}', r'square root of \1', text)
    text = re.sub(r'(?<=\d)\s*/\s*(?=-?\d)', ' over ', text)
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
    # 14. Remove markdown styling characters while strictly preserving Arabic diacritics (harakat / tanween)
    text = re.sub(r'[*_~`#\$\\]', ' ', text)
    text = re.sub(r'[\{\}\[\]\(\)]', ' ', text)
    text = re.sub(r'call:defaultapi:\S+', '', text)
    text = re.sub(r'manageboard_g\S+', '', text)
    # 15. Turn trailing colons into natural comma pauses (e.g. "Note: " -> "Note, ")
    text = re.sub(r'(?<=\w):(?=\s)', ',', text)
    # 16. Clean spaces before apostrophes (e.g. "I 'm" -> "I'm", "we 're" -> "we're", "Let 's" -> "Let's")
    text = re.sub(r'([a-zA-Z0-9])\s+([\'’](?:[a-zA-Z]+|\b))', r'\1\2', text)
    # 17. Fix split brand names (e.g. "Lear ny" -> "Learny")
    text = re.sub(r'\bLear\s+ny\b', 'Learny', text, flags=re.IGNORECASE)
    # 18. Normalize punctuation spacing
    text = re.sub(r'\s+([,.:;!?])', r'\1', text)
    # 19. Remove isolated stray dots
    text = re.sub(r'(?<=\s)\.(?=\s|$)', '', text)
    text = re.sub(r'^\s*\.\s*', '', text)
    # 20. Clean up extra whitespace
    text = re.sub(r'\s+', ' ', text)
    return text.strip()


class TTSService:
    def __init__(self):
        self.active_tasks = 0
        self.MAX_CONCURRENT_TASKS = 4
        # Dedicated Edge-TTS semaphore to avoid connection flooding/rate-limits
        self.edge_semaphore = asyncio.Semaphore(4)
        self.voices = {}  # Cache loaded PiperVoice instances
        self.voice_locks: dict[str, threading.Lock] = {}
        self.audio_cache: dict[str, str] = {}  # In-memory bounded cache: hash -> base64
        self.MAX_AUDIO_CACHE_SIZE = 1500
        # Per-client sliding window rate limiter: client_id -> list of timestamps
        self.rate_limit_records: dict[str, list[float]] = defaultdict(list)

    async def _store_cache(self, key: str, value: str) -> None:
        """Stores audio in Redis with fallback to memory cache while bounding total items."""
        await cache_service.set_tts_audio(key, value)

    def check_rate_limit(self, client_id: str, max_requests: int = 30, window_seconds: float = 60.0) -> bool:
        """
        Sliding-window rate limiter per user/IP. Returns True if allowed, False if throttled.
        """
        now = time.time()
        timestamps = self.rate_limit_records[client_id]
        self.rate_limit_records[client_id] = [ts for ts in timestamps if now - ts < window_seconds]
        if len(self.rate_limit_records[client_id]) >= max_requests:
            print(f"[TTSService] ⛔ Rate limit exceeded for {client_id}")
            return False
        self.rate_limit_records[client_id].append(now)
        return True

    async def synthesize(
        self,
        text: str,
        language_code: str = "en-US",
        gender: str | None = None,
        use_cache: bool = True,
    ) -> str | None:
        text = clean_markdown_for_tts(text)
        if not text:
            return None

        raw_lang = language_code.split("-")[0].lower()
        lang_code_map = {
            "english": "en",
            "spanish": "es",
            "french": "fr",
            "german": "de",
            "arabic": "ar",
        }
        lang = lang_code_map.get(raw_lang, raw_lang)

        # Default Female Voices for each supported language
        lang_female_defaults = {
            "ar": "ar-EG-SalmaNeural",          # Microsoft Edge TTS Female Arabic
            "en": "en_US-lessac-medium",         # Piper Female English
            "es": "es_ES-sharvard-medium",       # Piper Female Spanish
            "fr": "fr_FR-upmc-medium",           # Piper Female French
            "de": "de_DE-kerstin-low",           # Piper Female German
        }

        # Resolve target voice_id
        if gender and gender not in ("MALE", "FEMALE", "en_us_male", "en_us_female", "default"):
            voice_id = gender
        else:
            voice_id = lang_female_defaults.get(lang, "en_US-lessac-medium")

        cache_key = hashlib.sha256(f"speech-v3:{text.strip()}:{lang}:{voice_id}".encode("utf-8")).hexdigest()
        if use_cache:
            cached_audio = await cache_service.get_tts_audio(cache_key)
            if cached_audio:
                print(f"[TTSService] ⚡ Cache Hit for [{lang}:{voice_id}] ({len(text)} chars)")
                return cached_audio

        # Queue checking with max 2.5s wait
        start_time = time.time()
        while self.active_tasks >= self.MAX_CONCURRENT_TASKS:
            if time.time() - start_time > 2.5:
                print("[TTSService] ⚠️ TTS Queue saturated (>2.5s), triggering fallback to Web Speech API.")
                return "FALLBACK_TO_WEB_TTS"
            await asyncio.sleep(0.08)

        self.active_tasks += 1
        try:
            # -------------------------------------------------------------
            # 1. ARABIC OR NEURAL VOICES: TRY EDGE TTS FIRST
            # -------------------------------------------------------------
            is_arabic = (lang == "ar" or "ar-" in voice_id.lower())
            is_edge_voice = ("Neural" in voice_id or is_arabic)

            if is_edge_voice:
                edge_voice_to_use = voice_id if "Neural" in voice_id else "ar-EG-SalmaNeural"
                print(f"[TTSService] 🌐 ===> Synthesizing Arabic via Microsoft Edge-TTS [{edge_voice_to_use}] | Text: '{text[:60]}...'")
                
                edge_result = await self._synthesize_edge_tts(text, edge_voice_to_use, lang)
                if edge_result and edge_result != "FALLBACK_TO_WEB_TTS":
                    print(f"[TTSService] ✅ Microsoft Edge-TTS Success: [{edge_voice_to_use}]")
                    if use_cache:
                        await self._store_cache(cache_key, edge_result)
                    return edge_result

                # Fallback for Arabic: if Edge TTS fails, fallback to local Arabic Piper model
                if is_arabic:
                    print("[TTSService] ⚠️ Microsoft Edge-TTS unavailable for Arabic. Falling back to local Piper Arabic model...")
                    piper_arabic = await self._synthesize_piper(text, "ar_JO-kareem-low")
                    if piper_arabic and piper_arabic != "FALLBACK_TO_WEB_TTS":
                        print("[TTSService] ✅ Local Piper Arabic Success: [ar_JO-kareem-low]")
                        if use_cache:
                            await self._store_cache(cache_key, piper_arabic)
                        return piper_arabic

                print("[TTSService] ⚠️ Both Edge-TTS and Piper failed for Arabic. Returning FALLBACK_TO_WEB_TTS.")
                return "FALLBACK_TO_WEB_TTS"

            # -------------------------------------------------------------
            # 2. OTHER LANGUAGES: TRY LOCAL PIPER FEMALE MODELS
            # -------------------------------------------------------------
            print(f"[TTSService] 🎙️ ===> Synthesizing via Piper [{voice_id}] | Text: '{text[:60]}...'")
            piper_result = await self._synthesize_piper(text, voice_id)
            if piper_result and piper_result != "FALLBACK_TO_WEB_TTS":
                print(f"[TTSService] ✅ Local Piper Success: [{voice_id}]")
                if use_cache:
                    await self._store_cache(cache_key, piper_result)
                return piper_result

            # 3. Fallback to Web Speech API
            print(f"[TTSService] ⚠️ Piper model [{voice_id}] unavailable. Returning FALLBACK_TO_WEB_TTS.")
            return "FALLBACK_TO_WEB_TTS"

        except Exception as err:
            print(f"[TTSService] ❌ Unexpected exception during TTS synthesis: {err}")
            return "FALLBACK_TO_WEB_TTS"
        finally:
            self.active_tasks -= 1

    async def _synthesize_edge_tts(self, text: str, voice_id: str, lang: str) -> str | None:
        """
        Synthesize via Microsoft Edge TTS with strict concurrency semaphore and timeout.
        Uses a calm, clear rate (-10%) optimized for students and language learners.
        """
        try:
            import edge_tts
        except ImportError:
            print("[TTSService] ❌ edge_tts package not installed.")
            return None

        try:
            # Guard Edge TTS with semaphore and 6-second timeout (-10% speaking rate for crystal clarity)
            async with self.edge_semaphore:
                communicate = edge_tts.Communicate(str(text), voice_id, rate="-10%")
                audio_data = b""

                async def fetch_stream():
                    nonlocal audio_data
                    async for chunk in communicate.stream():
                        if chunk.get("type") == "audio" and "data" in chunk:
                            audio_data += chunk["data"]  # type: ignore

                await asyncio.wait_for(fetch_stream(), timeout=6.0)

                if audio_data:
                    return base64.b64encode(audio_data).decode("utf-8")
                return None
        except asyncio.TimeoutError:
            print(f"[TTSService] ⚠️ Microsoft Edge-TTS timed out for voice {voice_id}.")
            return None
        except Exception as e:
            print(f"[TTSService] ⚠️ Microsoft Edge-TTS error for voice {voice_id}: {e}")
            return None

    async def _synthesize_piper(self, text: str, voice_id: str) -> str | None:
        """
        Synthesize via local Piper ONNX model with length_scale=1.14 for calm, clear pacing.
        """
        onnx_path = os.path.abspath(
            os.path.join(os.path.dirname(__file__), f"../../../models/piper/{voice_id}.onnx")
        )

        if not os.path.exists(onnx_path):
            print(f"[TTSService] ⚠️ Piper ONNX model not found: {onnx_path}")
            return None

        # Piper's phonemizer and a loaded voice are shared across concurrent sentence jobs.
        # Serialize each voice's synthesis, including its initial model load.
        voice_lock = self.voice_locks.setdefault(onnx_path, threading.Lock())

        def run_piper_sync():
            from piper import PiperVoice
            from piper.config import SynthesisConfig

            with voice_lock:
                if onnx_path not in self.voices:
                    self.voices[onnx_path] = PiperVoice.load(onnx_path)
                voice = self.voices[onnx_path]
                wav_io = io.BytesIO()
                syn_config = SynthesisConfig(length_scale=1.14, volume=0.85)
                with wave.open(wav_io, "wb") as wav_file:
                    voice.synthesize_wav(text, wav_file, syn_config=syn_config)
                return base64.b64encode(wav_io.getvalue()).decode("utf-8")

        try:
            b64_audio = await asyncio.to_thread(run_piper_sync)
            return b64_audio
        except Exception as e:
            print(f"[TTSService] ❌ Error in Piper synthesis ({voice_id}): {e}")
            return None

    async def get_landing_samples(self) -> dict:
        """
        High-performance pre-synthesized female voice samples for Why Learny Labs showcase.
        Includes fully diacritized (mushakkal) Arabic text.
        """
        LANDING_TTS_DEFINITIONS = {
            "ar": {
                "language": "ar",
                "tutor_name": "Salma",
                "voice_name": "Salma (Neural, Edge TTS)",
                "voice_id": "ar-EG-SalmaNeural",
                "transcript": "مَرْحَبًا بِكِ فِي لِيرْنِي لَابْسْ. أَنَا مُعَلِّمَتُكِ الذَّكِيَّةُ، وَمُسْتَعِدَّةٌ لِمُسَاعَدَتِكِ فِي فَهْمِ كُلِّ خَطْوَةٍ بِوُضُوحٍ.",
                "tts_text": "مَرْحَبًا بِكِ فِي لِيرْنِي لَابْسْ. أَنَا مُعَلِّمَتُكِ الذَّكِيَّةُ، وَمُسْتَعِدَّةٌ لِمُسَاعَدَتِكِ فِي فَهْمِ كُلِّ خَطْوَةٍ بِوُضُوحٍ.",
            },
            "en": {
                "language": "en",
                "tutor_name": "Aria",
                "voice_name": "Lessac (Female, Piper)",
                "voice_id": "en_US-lessac-medium",
                "transcript": "Welcome to Learny Labs. I'm your AI tutor, ready to explore any concept with you step by step.",
                "tts_text": "Welcome to Learny Labs. I am your AI tutor, ready to explore any concept with you step by step.",
            },
            "es": {
                "language": "es",
                "tutor_name": "Sofia",
                "voice_name": "Sharvard (Female, Piper)",
                "voice_id": "es_ES-sharvard-medium",
                "transcript": "Bienvenida a Learny Labs. Soy tu tutora personal, lista para explorar cualquier concepto paso a paso.",
                "tts_text": "Bienvenida a Learny Labs. Soy tu tutora personal, lista para explorar cualquier concepto paso a paso.",
            },
            "fr": {
                "language": "fr",
                "tutor_name": "Claire",
                "voice_name": "UPMC (Female, Piper)",
                "voice_id": "fr_FR-upmc-medium",
                "transcript": "Bienvenue sur Learny Labs. Je suis votre tutrice personnelle, prête à vous guider pas à pas.",
                "tts_text": "Bienvenue sur Learny Labs. Je suis votre tutrice personnelle, prête à vous guider pas à pas.",
            },
            "de": {
                "language": "de",
                "tutor_name": "Hannah",
                "voice_name": "Kerstin (Female, Piper)",
                "voice_id": "de_DE-kerstin-low",
                "transcript": "Willkommen bei Learny Labs. Ich bin deine persönliche Tutorin und begleite dich Schritt für Schritt.",
                "tts_text": "Willkommen bei Learny Labs. Ich bin deine persönliche Tutorin und begleite dich Schritt für Schritt.",
            },
        }

        results = {}
        for lang, item in LANDING_TTS_DEFINITIONS.items():
            b64_audio = await self.synthesize(
                text=item["tts_text"],
                language_code=item["language"],
                gender=item["voice_id"],
                use_cache=True,
            )
            results[lang] = {
                "language": item["language"],
                "tutor_name": item["tutor_name"],
                "voice_name": item["voice_name"],
                "transcript": item["transcript"],
                "audio_base64": b64_audio or "",
            }
        return results

    async def close(self):
        self.voices.clear()
        self.audio_cache.clear()
        self.rate_limit_records.clear()


tts_service = TTSService()
