import httpx
import re
from app.core.config import get_settings

def clean_markdown_for_tts(text: str) -> str:
    if not text:
        return ""
    # Remove HTML tags
    text = re.sub(r'<[^>]+>', '', text)
    # Remove image links ![alt](url) -> ""
    text = re.sub(r'!\[([^\]]*)\]\([^)]+\)', '', text)
    # Replace markdown links [text](url) -> text
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    # Remove bold, italics, strikethrough, inline code
    text = re.sub(r'(\*\*|__)(.*?)\1', r'\2', text)
    text = re.sub(r'(\*|_)(.*?)\1', r'\2', text)
    text = re.sub(r'(~~)(.*?)\1', r'\2', text)
    text = re.sub(r'(`+)(.*?)\1', r'\2', text)
    # Remove blockquotes, headers, list markers
    text = re.sub(r'^\s*>\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*#+\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*+]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*\d+\.\s+', '', text, flags=re.MULTILINE)
    # Cleanup remaining isolated formatting characters
    text = re.sub(r'[*_~`#]', '', text)
    return text.strip()

class TTSService:
    async def synthesize(self, text: str, language_code: str = "en-US", gender: str = "MALE") -> str | None:
        text = clean_markdown_for_tts(text)
        if not text:
            return None

        settings = get_settings()
        api_key = settings.GOOGLE_TTS_API_KEY
        if not api_key:
            return None

        url = f"https://texttospeech.googleapis.com/v1/text:synthesize?key={api_key}"
        
        gender = gender.upper()
        
        # Depending on the language, Wavenet voices have variants A, B, C, D which map to different genders
        # Usually A is female, D is male.
        variant = "D" if gender == "MALE" else "A"
        
        voice_name = f"{language_code}-Wavenet-{variant}"
        # If language code is poorly formatted, fallback to en-US
        if len(language_code) < 5:
            language_code = "en-US"
            voice_name = f"en-US-Wavenet-{variant}"
        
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

        async with httpx.AsyncClient() as client:
            try:
                response = await client.post(url, json=payload, timeout=10.0)
                if response.status_code == 200:
                    data = response.json()
                    return data.get("audioContent")
                return None
            except Exception:
                return None

tts_service = TTSService()
