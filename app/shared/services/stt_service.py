import logging
from typing import Optional

logger = logging.getLogger("learny.stt")

class AudioTranscriptionService:
    """
    Dedicated high-speed audio speech-to-text service.
    Transcribes student voice recordings into text using Gemini.
    """

    async def transcribe_audio(
        self,
        audio_bytes: bytes,
        mime_type: str = "audio/wav",
        language_hint: Optional[str] = None
    ) -> str:
        """
        Audio transcription via Gemini is completely disabled to avoid LLM audio token costs.
        STT is handled 100% locally on the client (native Web Speech API or local in-browser Whisper).
        Audio never reaches Gemini AI.
        """
        logger.warning("[AudioTranscriptionService] Server-side audio transcription via LLM is disabled. STT runs locally on the client.")
        return ""

stt_service = AudioTranscriptionService()
