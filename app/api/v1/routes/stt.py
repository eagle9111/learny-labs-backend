import os
import shutil
import tempfile
import logging
from fastapi import APIRouter, UploadFile, File, HTTPException, status
from app.services.agent.whisper_service import whisper_service

logger = logging.getLogger(__name__)
router = APIRouter()

@router.post("/transcribe", status_code=status.HTTP_200_OK)
def transcribe_audio(file: UploadFile = File(...)):
    """
    Receives binary audio file (e.g. wav, mp3, m4a, webm) and transcribes it locally using faster-whisper.
    """
    if not file:
        raise HTTPException(status_code=400, detail="No audio file uploaded")

    # Generate a safe temporary file path
    suffix = os.path.splitext(file.filename)[1] if file.filename else ".wav"
    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
        temp_file_path = temp_file.name

    try:
        # Write upload stream to local temp file
        file.file.seek(0)
        with open(temp_file_path, "wb") as buffer:
            shutil.copyfileobj(file.file, buffer)

        logger.info(f"[STT] Transcribing audio file saved at: {temp_file_path}")
        text = whisper_service.transcribe(temp_file_path)
        logger.info(f"[STT] Transcribed text: '{text}'")
        
        return {"text": text}
    except Exception as e:
        logger.error(f"[STT] Transcription route error: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Speech-to-Text transcription failed: {str(e)}"
        )
    finally:
        # Clean up local file resources
        if os.path.exists(temp_file_path):
            try:
                os.remove(temp_file_path)
            except Exception:
                pass
