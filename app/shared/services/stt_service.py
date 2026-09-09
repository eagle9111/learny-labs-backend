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
        Audio transcription via LLM is disabled in production to eliminate audio token costs.
        STT is handled 100% locally on the client via Native Web Speech API.
        Only pure text is sent to the LLM backend.
        """
        # --- PREVIOUS GEMINI MULTIMODAL AUDIO STT (COMMENTED OUT FOR PRODUCTION) ---
        # settings = get_settings()
        # target_model = settings.GEMINI_MODEL or "gemini-3.1-flash-lite"
        # client = get_llm_client()
        # lang_str = f" The spoken language is expected to be {language_hint}." if language_hint else ""
        # prompt = (
        #     f"Transcribe this spoken audio verbatim into text accurately.{lang_str} "
        #     "Output ONLY the transcribed words with natural punctuation. "
        #     "Do not output any timestamps, explanation, notes, speaker tags, or quotation marks. "
        #     "If the audio contains only silence, background noise, or breathing with no discernible speech, return an empty string."
        # )
        # response = await client.aio.models.generate_content(
        #     model=target_model,
        #     contents=types.Content(
        #         role="user",
        #         parts=[
        #             types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
        #             types.Part.from_text(text=prompt),
        #         ],
        #     ),
        # )
        # return (response.text or "").strip()
        # ----------------------------------------------------------------------------
        logger.warning("[AudioTranscriptionService] Server-side audio transcription via LLM is disabled. STT runs locally on the client.")
        return ""

stt_service = AudioTranscriptionService()
