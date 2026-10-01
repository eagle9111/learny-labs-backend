import hashlib
import logging
from typing import Optional
from google.genai import types
from app.core.config import get_settings
from app.core.llm_client import get_llm_client
from app.shared.services.cache_service import cache_service

logger = logging.getLogger("learny.vision")

class GeminiVisionService:
    """
    Dedicated one-time multimodal vision service.
    Analyzes visual educational documents, handwritten assignments, diagrams,
    illustrations, science charts, cartoon drawings, and math graphs using Gemini Vision.
    Transcribes all textual and mathematical formulas and provides thorough
    descriptions of visual elements to forward to the primary LLM (DeepSeek).
    """

    async def describe_image(
        self,
        image_bytes: bytes,
        filename: str = "",
        mime_type: str = "image/png"
    ) -> str:
        """
        Analyzes an image and returns a comprehensive markdown transcription and visual description.
        Results are cached via CacheService (Redis + in-memory fallback) to ensure Gemini is only
        called ONCE per unique image.
        """
        if not image_bytes:
            return ""

        # Normalize mime type
        normalized_mime = mime_type.lower().strip()
        if normalized_mime not in {"image/png", "image/jpeg", "image/webp", "image/gif"}:
            normalized_mime = "image/png"

        # Check cache by SHA256 of image bytes
        image_hash = hashlib.sha256(image_bytes).hexdigest()
        cached_desc = await cache_service.get_vision(image_hash)
        if cached_desc:
            logger.info(f"[GeminiVisionService] Cache hit for image '{filename}' (hash: {image_hash[:12]}). Returning cached description.")
            return cached_desc

        prompt = (
            f"You are an expert visual and educational document analyzer for an AI tutoring system. "
            f"The student has uploaded an educational image or worksheet: '{filename or 'study_image'}'.\n\n"
            f"Analyze this image thoroughly and provide:\n"
            f"1. **Exact Text & Formula Transcription**: Transcribe EVERY piece of readable text, question numbers, sub-problems, headings, captions, algebraic expressions, mathematical symbols, equations, and handwritten notes verbatim.\n"
            f"2. **Visual & Diagrammatic Elements**: Describe all visual components in detail: geometric figures, circuit diagrams, graphs (axes, scales, curves, plotted points), science models, flowcharts, or tables.\n"
            f"3. **Completeness & Structure**: Transcribe all visible problems and sections faithfully and completely.\n\n"
            f"Be precise, structured, and completely faithful to the original image. Never invent or hallucinate text that is not visible."
        )

        settings = get_settings()

        # -------------------------------------------------------------
        # TIER 1 (PRIMARY): DeepSeek Vision
        # -------------------------------------------------------------
        if settings.DEEPSEEK_API_KEY:
            try:
                import base64
                import httpx
                b64 = base64.b64encode(image_bytes).decode("utf-8")
                base_url = (settings.DEEPSEEK_BASE_URL or "https://api.deepseek.com").rstrip("/")
                ds_model = settings.DEEPSEEK_MODEL or "deepseek-flash"

                logger.info(f"[VisionService] [Tier 1: DeepSeek Vision] Calling {ds_model} for '{filename}' ({len(image_bytes)} bytes)...")
                payload = {
                    "model": ds_model,
                    "messages": [
                        {
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {
                                    "type": "image_url",
                                    "image_url": {
                                        "url": f"data:{normalized_mime};base64,{b64}"
                                    }
                                }
                            ]
                        }
                    ],
                    "temperature": 0.1
                }

                async with httpx.AsyncClient(timeout=35.0) as http_client:
                    resp = await http_client.post(
                        f"{base_url}/chat/completions",
                        headers={
                            "Authorization": f"Bearer {settings.DEEPSEEK_API_KEY}",
                            "Content-Type": "application/json"
                        },
                        json=payload
                    )
                    if resp.status_code == 200:
                        data = resp.json()
                        desc = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                        if desc and desc.strip():
                            await cache_service.set_vision(image_hash, desc.strip(), ttl_seconds=86400)
                            logger.info(f"[VisionService] [Tier 1: DeepSeek Vision] Description generated successfully for '{filename}' ({len(desc)} chars).")
                            return desc.strip()
                    else:
                        logger.warning(f"[VisionService] [Tier 1: DeepSeek Vision] Returned status {resp.status_code}: {resp.text[:150]}. Falling back to Gemini...")
            except Exception as ds_err:
                logger.warning(f"[VisionService] [Tier 1: DeepSeek Vision] Failed: {ds_err}. Falling back to Gemini Vision...")

        # -------------------------------------------------------------
        # TIER 2 (FALLBACK 1): Gemini Vision (from .env)
        # -------------------------------------------------------------
        target_model = settings.GEMINI_MODEL or "gemini-3.8-flash"
        candidate_models = [target_model, "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
        unique_models: list[str] = []
        for m in candidate_models:
            if m and m not in unique_models:
                unique_models.append(m)

        try:
            client = get_llm_client()
            for model_name in unique_models:
                try:
                    logger.info(f"[VisionService] [Tier 2: Gemini Vision] Calling {model_name} for '{filename}' ({len(image_bytes)} bytes)...")
                    response = await client.aio.models.generate_content(
                        model=model_name,
                        contents=[
                            types.Part.from_bytes(data=image_bytes, mime_type=normalized_mime),
                            types.Part.from_text(text=prompt)
                        ]
                    )
                    description = response.text or ""
                    if description.strip():
                        await cache_service.set_vision(image_hash, description.strip(), ttl_seconds=86400)
                        logger.info(f"[VisionService] [Tier 2: Gemini Vision] Description generated successfully for '{filename}' ({len(description)} chars).")
                        return description.strip()
                except Exception as gen_err:
                    err_str = str(gen_err)
                    if "404" in err_str or "NOT_FOUND" in err_str:
                        logger.warning(f"[VisionService] [Tier 2: Gemini Vision] Model '{model_name}' not available. Trying next candidate...")
                        continue
                    else:
                        logger.error(f"[VisionService] [Tier 2: Gemini Vision] Error with {model_name}: {gen_err}")
                        break
        except Exception as client_err:
            logger.error(f"[VisionService] [Tier 2: Gemini Vision] Client init error: {client_err}")

        # If both Tier 1 and Tier 2 fail, caller will fall back to Tier 3 (Local Engines / RapidOCR)
        logger.warning(f"[VisionService] Both DeepSeek Vision and Gemini Vision failed for '{filename}'. Falling back to Tier 3 (Local Engines).")
        return ""

gemini_vision_service = GeminiVisionService()
