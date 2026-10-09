import logging
import asyncio
from fastapi import APIRouter, WebSocket, WebSocketDisconnect, Query, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from limits import parse_many
from app.core.config import get_settings
from app.core.rate_limiter import limiter
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.shared.services.distributed_lock_service import distributed_lock_service
from app.shared.services.deepgram_service import deepgram_streaming_service

logger = logging.getLogger("learny.stt_route")

router = APIRouter()

@router.websocket("/ws")
async def websocket_stt_stream(
    websocket: WebSocket,
    language: str = Query("en-US", description="Target spoken language (e.g., en-US, ar, es, fr, de)"),
    db: AsyncSession = Depends(get_db),
):
    """
    On-demand real-time speech-to-text WebSocket streaming endpoint.
    Client opens socket only when microphone is pressed, streams audio buffers,
    receives real-time transcriptions from Deepgram Nova-3 Monolingual, and closes upon completion.
    The model tier is managed securely and exclusively by backend settings.
    """
    settings = get_settings()
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.cors_origins_list:
        await websocket.close(code=1008)
        return
    try:
        user = await get_current_user(websocket, db)
    except HTTPException:
        await websocket.close(code=1008)
        return
    user_id = str(user.id)
    has_credits = (user.credits or 0) > 0
    # Release the authentication transaction before opening a long-lived stream.
    await db.rollback()
    if not has_credits:
        await websocket.close(code=1008)
        return
    try:
        for connection_limit in parse_many(settings.STT_CONNECTION_LIMIT):
            allowed = await run_in_threadpool(limiter._limiter.hit, connection_limit, "stt", user_id)
            if not allowed:
                await websocket.close(code=1008)
                return
        async with distributed_lock_service.acquire(
            f"stt:{user_id}", timeout_seconds=150, blocking_timeout=2,
            require_distributed=settings.ENVIRONMENT.lower() == "production",
        ):
            await websocket.accept()
            await asyncio.wait_for(
                deepgram_streaming_service.stream_audio_session(
                    client_ws=websocket, language=language or "en-US"
                ), timeout=120,
            )
    except WebSocketDisconnect:
        logger.info("[STT /ws] Client disconnected from STT stream")
    except asyncio.TimeoutError:
        logger.info("[STT /ws] Stream duration limit reached")
    except Exception:
        logger.warning("[STT /ws] Speech service unavailable")
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
