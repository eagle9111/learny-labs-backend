import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query
from app.shared.services.deepgram_service import deepgram_streaming_service

logger = logging.getLogger("learny.stt_route")

router = APIRouter()

@router.websocket("/ws")
async def websocket_stt_stream(
    websocket: WebSocket,
    language: str = Query("en-US", description="Target spoken language (e.g., en-US, ar, es, fr, de)")
):
    """
    On-demand real-time speech-to-text WebSocket streaming endpoint.
    Client opens socket only when microphone is pressed, streams audio buffers,
    receives real-time transcriptions from Deepgram Nova-3 Monolingual, and closes upon completion.
    The model tier is managed securely and exclusively by backend settings.
    """
    await websocket.accept()
    try:
        await deepgram_streaming_service.stream_audio_session(
            client_ws=websocket,
            language=language or "en-US"
        )
    except WebSocketDisconnect:
        logger.info("[STT /ws] Client disconnected from STT stream")
    except Exception as e:
        logger.warning(f"[STT /ws] STT session ended with notice: {e}")
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
