import logging
import os
from faster_whisper import WhisperModel

logger = logging.getLogger(__name__)

class WhisperService:
    def __init__(self):
        self._model = None
        # Default to tiny for fast CPU local inference
        self.model_size = os.getenv("WHISPER_MODEL_SIZE", "tiny")

    def _get_model(self) -> WhisperModel:
        if self._model is None:
            logger.info(f"[WhisperService] Loading Whisper model '{self.model_size}' (CPU, int8)...")
            self._model = WhisperModel(self.model_size, device="cpu", compute_type="int8")
            logger.info("[WhisperService] Model loaded successfully.")
        return self._model

    def transcribe(self, audio_file_path: str) -> str:
        """
        Transcribes the audio file located at audio_file_path to text using faster-whisper.
        Filters out common Whisper silence/noise hallucinations.
        """
        try:
            model = self._get_model()
            # Set thresholds to reduce hallucinations on silent/noisy parts
            segments, info = model.transcribe(
                audio_file_path,
                beam_size=5,
                no_speech_threshold=0.6,
                log_prob_threshold=-1.0
            )
            transcribed_text = " ".join([segment.text for segment in segments]).strip()

            # Common Whisper noise/silence hallucination phrases
            hallucinations = {
                "thank you", "thank you.", "thank you for watching", "thank you for watching.",
                "subtitles by", "subtitles by amara.org", "amara", "amara.org", "watching", "you"
            }

            clean_text = transcribed_text.lower().strip(" .,!?")
            if clean_text in hallucinations or len(clean_text) <= 1:
                logger.info(f"[WhisperService] Suppressed Whisper noise/hallucination: '{transcribed_text}'")
                return ""

            return transcribed_text
        except Exception as e:
            logger.error(f"[WhisperService] Transcription failed: {e}")
            raise e

whisper_service = WhisperService()
