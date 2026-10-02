import base64
import hashlib
import logging
from typing import Optional
import httpx
from google.genai import types
from app.core.config import get_settings
from app.core.llm_client import get_llm_client
from app.shared.services.cache_service import cache_service

logger = logging.getLogger("learny.vision")

class GeminiVisionService:
    """
    Dedicated multimodal vision service.
    Analyzes visual educational documents, worksheets, diagrams, illustrations,
    and math graphs using Qwen Vision (Tier 1) with automatic fallback to Gemini Vision (Tier 2)
    and Local OCR (Tier 3).
    Transcribes all textual and mathematical formulas and provides thorough
    descriptions of visual elements for the AI tutoring agents.
    """

    async def describe_image(
        self,
        image_bytes: bytes,
        filename: str = "",
        mime_type: str = "image/png"
    ) -> str:
        """
        Analyzes an image and returns a comprehensive markdown transcription and visual description.
        Results are cached via CacheService (Redis + in-memory fallback) to ensure the vision model
        is only called ONCE per unique image.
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
            logger.info(f"[VisionService] Cache hit for image '{filename}' (hash: {image_hash[:12]}). Returning cached description.")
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
        # TIER 1 (PRIMARY): Qwen Vision (Multimodal Visual Transcription)
        # -------------------------------------------------------------
        if settings.QWEN_API_KEY:
            target_vl_model = settings.QWEN_VISION_MODEL or "qwen-vl-plus"
            candidate_vl_models = [target_vl_model, "qwen-vl-plus", "qwen-vl-max"]
            unique_vl_models: list[str] = []
            for m in candidate_vl_models:
                if m and m not in unique_vl_models:
                    unique_vl_models.append(m)

            b64_image = base64.b64encode(image_bytes).decode("utf-8")
            data_url = f"data:{normalized_mime};base64,{b64_image}"
            base_url = (settings.QWEN_BASE_URL or "https://dashscope-intl.aliyuncs.com/compatible-mode/v1").rstrip("/")
            url = f"{base_url}/chat/completions"
            headers = {
                "Authorization": f"Bearer {settings.QWEN_API_KEY}",
                "Content-Type": "application/json",
            }

            for model_name in unique_vl_models:
                try:
                    logger.info(f"[VisionService] [Tier 1: Qwen Vision] Calling {model_name} for '{filename}' ({len(image_bytes)} bytes)...")
                    payload = {
                        "model": model_name,
                        "messages": [{
                            "role": "user",
                            "content": [
                                {"type": "text", "text": prompt},
                                {"type": "image_url", "image_url": {"url": data_url}}
                            ]
                        }],
                        "max_tokens": 4096,
                    }
                    async with httpx.AsyncClient(timeout=httpx.Timeout(connect=15.0, read=45.0, write=20.0, pool=15.0)) as client:
                        resp = await client.post(url, headers=headers, json=payload)
                        if resp.status_code == 200:
                            data = resp.json()
                            desc = data.get("choices", [{}])[0].get("message", {}).get("content", "").strip()
                            if desc:
                                await cache_service.set_vision(image_hash, desc, ttl_seconds=86400)
                                logger.info(f"[VisionService] [Tier 1: Qwen Vision] Description generated successfully for '{filename}' ({len(desc)} chars).")
                                return desc
                        else:
                            logger.warning(f"[VisionService] [Tier 1: Qwen Vision] HTTP {resp.status_code} for {model_name}: {resp.text[:200]}")
                except Exception as qwen_err:
                    logger.warning(f"[VisionService] [Tier 1: Qwen Vision] Error with {model_name}: {qwen_err}")

        # -------------------------------------------------------------
        # TIER 2 (FALLBACK): Gemini Vision (Fast Multimodal Analysis)
        # -------------------------------------------------------------
        target_model = settings.GEMINI_MODEL or "gemini-3.8-flash"
        candidate_models = [target_model, "gemini-3.8-flash", "gemini-3.1-flash-lite", "gemini-3.6-flash", "gemini-3.5-flash-lite"]
        unique_models: list[str] = []
        for m in candidate_models:
            if m and m not in unique_models:
                unique_models.append(m)

        if settings.GEMINI_API_KEY:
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

        # If both Qwen Vision and Gemini Vision fail or are unavailable, caller will fall back to Tier 3 (Local OCR Engines)
        logger.warning(f"[VisionService] Vision models failed for '{filename}'. Falling back to Local OCR Engines.")
        return ""

gemini_vision_service = GeminiVisionService()
vision_service = gemini_vision_service
