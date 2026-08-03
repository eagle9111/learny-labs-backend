import httpx
import re
from app.core.config import get_settings

def clean_markdown_for_tts(text: str) -> str:
    if not text:
        return ""
    # 1. Remove board tags completely ([BOARD]...[/BOARD]) or any partial tags
    text = re.sub(r'\[BOARD\][\s\S]*?\[\/BOARD\]', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\[/?BOARD\]', '', text, flags=re.IGNORECASE)
    # 2. Remove HTML tags
    text = re.sub(r'<[^>]+>', '', text)
    # 3. Remove image links ![alt](url) -> ""
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', '', text)
    # 4. Replace markdown links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # 5. Remove blockquotes, headers, list markers
    text = re.sub(r'^\s*>\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*#+\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    # 6. Remove all asterisks, hashes, backticks, underscores, tildes unconditionally so TTS never speaks symbols or breaks
    text = re.sub(r'[*_~`#]', '', text)
    # 7. Clean up extra whitespace
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

class TTSService:
    def __init__(self):
        self._client: httpx.AsyncClient | None = None

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            limits = httpx.Limits(max_keepalive_connections=20, max_connections=50)
            timeout = httpx.Timeout(10.0, connect=5.0)
            self._client = httpx.AsyncClient(limits=limits, timeout=timeout)
        return self._client

    async def synthesize(self, text: str, language_code: str = "en-US", gender: str = "MALE") -> str | None:
        text = clean_markdown_for_tts(text)
        if not text:
            return None

        settings = get_settings()
        api_key = settings.GOOGLE_TTS_API_KEY
        if not api_key:
            return None

        url = f"https://texttospeech.googleapis.com/v1/text:synthesize?key={api_key}"
        
        gender = gender.strip()
        
        # If the provided gender is an exact voice name (e.g., "en-US-Journey-D")
        if len(gender) > 6 and "-" in gender:
            voice_name = gender
            # Extract language code from the voice name (e.g., "en-US")
            parts = voice_name.split("-")
            if len(parts) >= 2:
                language_code = f"{parts[0]}-{parts[1]}"
            gender = "NEUTRAL"
        else:
            gender = gender.upper()
            if gender not in ["MALE", "FEMALE"]:
                gender = "MALE"
            
            if len(language_code) < 5:
                language_code = "en-US"

            if language_code == "en-US":
                voice_name = "en-US-Journey-D" if gender == "MALE" else "en-US-Journey-F"
            elif language_code == "ar-XA":
                voice_name = "ar-XA-Wavenet-B" if gender == "MALE" else "ar-XA-Wavenet-A"
            elif language_code == "es-ES":
                voice_name = "es-ES-Neural2-B" if gender == "MALE" else "es-ES-Neural2-A"
            elif language_code == "fr-FR":
                voice_name = "fr-FR-Neural2-B" if gender == "MALE" else "fr-FR-Neural2-A"
            elif language_code == "de-DE":
                voice_name = "de-DE-Neural2-B" if gender == "MALE" else "de-DE-Neural2-A"
            else:
                variant = "D" if gender == "MALE" else "A"
                voice_name = f"{language_code}-Wavenet-{variant}"
        
        payload = {
            "input": {"text": text},
            "voice": {
                "languageCode": language_code,
                "name": voice_name,
                "ssmlGender": gender
            },
            "audioConfig": {
                "audioEncoding": "MP3"
            }
        }

        try:
            client = await self._get_client()
            response = await client.post(url, json=payload)
            if response.status_code == 200:
                data = response.json()
                return data.get("audioContent")
            return None
        except Exception:
            return None

    async def close(self):
        if self._client and not self._client.is_closed:
            await self._client.aclose()

tts_service = TTSService()
