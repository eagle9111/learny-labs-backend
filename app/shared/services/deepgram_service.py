import asyncio
import json
import logging
import urllib.parse
from typing import Optional
from fastapi import WebSocket, WebSocketDisconnect
import websockets
from websockets.exceptions import ConnectionClosed
from app.core.config import get_settings

logger = logging.getLogger("learny.deepgram")

class DeepgramStreamingService:
    """
    Service managing real-time WebSocket proxy to Deepgram Live Transcription API.
    Streams raw audio from the frontend client to Deepgram Nova-3 Monolingual (mono channel)
    and relays transcribed JSON results back to the client in real-time.
    """

    DEEPGRAM_WS_URL = "wss://api.deepgram.com/v1/listen"

    # Language mapping for Deepgram Nova-3 Monolingual
    LANGUAGE_MAP = {
        "en": "en-US",
        "english": "en-US",
        "en-us": "en-US",
        "ar": "ar",
        "arabic": "ar",
        "ar-sa": "ar",
        "es": "es",
        "spanish": "es",
        "es-es": "es",
        "fr": "fr",
        "french": "fr",
        "fr-fr": "fr",
        "de": "de",
        "german": "de",
        "de-de": "de",
    }

    def resolve_language_code(self, lang: Optional[str]) -> str:
        if not lang:
            return "en-US"
        cleaned = lang.strip().lower()
        return self.LANGUAGE_MAP.get(cleaned, cleaned)

    def build_deepgram_url(self, language: str = "en-US", model: Optional[str] = None) -> str:
        settings = get_settings()
        active_model = model or getattr(settings, "DEEPGRAM_MODEL", "nova-3") or "nova-3"
        resolved_lang = self.resolve_language_code(language)
        params = {
            "model": active_model,
            "language": resolved_lang,
            "smart_format": "true",
            "interim_results": "true",
            "endpointing": "800",     # 800ms pause tolerance for fast, conversational turn response
            "vad_events": "true",
        }
        query_string = urllib.parse.urlencode(params)
        return f"{self.DEEPGRAM_WS_URL}?{query_string}"

    async def stream_audio_session(
        self,
        client_ws: WebSocket,
        language: str = "en-US"
    ) -> None:
        settings = get_settings()
        api_key = settings.DEEPGRAM_STT
        model = getattr(settings, "DEEPGRAM_MODEL", "nova-3") or "nova-3"

        if not api_key:
            logger.error("[DeepgramStreamingService] DEEPGRAM_STT key is missing in environment.")
            await client_ws.send_text(json.dumps({
                "type": "Error",
                "message": "Deepgram STT service is not configured on the server."
            }))
            await client_ws.close(code=1008, reason="Deepgram API key missing")
            return

        target_url = self.build_deepgram_url(language=language, model=model)
        headers = {
            "Authorization": f"Token {api_key}"
        }

        logger.info(f"[DeepgramStreamingService] Connecting to Deepgram Live: {target_url}")

        try:
            async with websockets.connect(
                target_url,
                additional_headers=headers,
                ping_interval=20,
                ping_timeout=10,
                max_size=10 * 1024 * 1024
            ) as dg_ws:
                # Notify client that upstream connection is established
                await client_ws.send_text(json.dumps({
                    "type": "Connected",
                    "model": model,
                    "language": self.resolve_language_code(language)
                }))

                # Task 1: Forward incoming audio chunks from Client -> Deepgram
                async def client_to_dg():
                    try:
                        received_bytes = 0
                        while True:
                            message = await client_ws.receive()
                            if "bytes" in message and message["bytes"]:
                                received_bytes += len(message["bytes"])
                                if len(message["bytes"]) > 256 * 1024 or received_bytes > 8 * 1024 * 1024:
                                    await client_ws.close(code=1009, reason="Audio limit exceeded")
                                    break
                                await dg_ws.send(message["bytes"])
                            elif "text" in message and message["text"]:
                                if len(message["text"]) > 1024:
                                    await client_ws.close(code=1009)
                                    break
                                # Allow client control messages (e.g., CloseStream or keepalive)
                                try:
                                    payload = json.loads(message["text"])
                                    msg_type = payload.get("type")
                                    if msg_type in ("KeepAlive", "Finalize"):
                                        await dg_ws.send(json.dumps({"type": msg_type}))
                                    elif msg_type in ("CloseStream", "Stop"):
                                        # Send Deepgram empty buffer or close frame
                                        await dg_ws.send(b"")
                                        break
                                except json.JSONDecodeError:
                                    pass
                            elif message.get("type") == "websocket.disconnect":
                                break
                    except (WebSocketDisconnect, ConnectionClosed, asyncio.CancelledError):
                        pass
                    except Exception as e:
                        logger.warning(f"[DeepgramStreamingService] client_to_dg warning: {e}")

                # Task 2: Forward transcription events from Deepgram -> Client
                async def dg_to_client():
                    try:
                        async for raw_msg in dg_ws:
                            if isinstance(raw_msg, bytes):
                                raw_msg = raw_msg.decode("utf-8", errors="ignore")
                            await client_ws.send_text(raw_msg)
                    except (WebSocketDisconnect, ConnectionClosed, asyncio.CancelledError):
                        pass
                    except Exception as e:
                        logger.warning(f"[DeepgramStreamingService] dg_to_client warning: {e}")

                # Task 3: Background heartbeat to keep Deepgram connection permanently warm
                async def dg_keepalive():
                    try:
                        while True:
                            await asyncio.sleep(5)
                            await dg_ws.send(json.dumps({"type": "KeepAlive"}))
                    except (WebSocketDisconnect, ConnectionClosed, asyncio.CancelledError):
                        pass
                    except Exception:
                        pass

                task_client_to_dg = asyncio.create_task(client_to_dg())
                task_dg_to_client = asyncio.create_task(dg_to_client())
                task_dg_keepalive = asyncio.create_task(dg_keepalive())

                tasks = [task_client_to_dg, task_dg_to_client, task_dg_keepalive]
                try:
                    await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)

        except Exception as e:
            logger.error(f"[DeepgramStreamingService] Deepgram proxy error: {e}", exc_info=True)
            try:
                await client_ws.send_text(json.dumps({
                    "type": "Error",
                    "message": "Voice transcription is temporarily unavailable due to high demand. Please use text input for now."
                }))
            except Exception:
                pass


deepgram_streaming_service = DeepgramStreamingService()
