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
        # TIER 1 (PRIMARY): Gemini Vision (Fast Multimodal Analysis)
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
                        logger.info(f"[VisionService] [Tier 1: Gemini Vision] Calling {model_name} for '{filename}' ({len(image_bytes)} bytes)...")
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
                            logger.info(f"[VisionService] [Tier 1: Gemini Vision] Description generated successfully for '{filename}' ({len(description)} chars).")
                            return description.strip()
                    except Exception as gen_err:
                        err_str = str(gen_err)
                        if "404" in err_str or "NOT_FOUND" in err_str:
                            logger.warning(f"[VisionService] [Tier 1: Gemini Vision] Model '{model_name}' not available. Trying next candidate...")
                            continue
                        else:
                            logger.error(f"[VisionService] [Tier 1: Gemini Vision] Error with {model_name}: {gen_err}")
                            break
            except Exception as client_err:
                logger.error(f"[VisionService] [Tier 1: Gemini Vision] Client init error: {client_err}")
        # If Gemini Vision fails or is unavailable, caller will fall back to Tier 2 (Local OCR Engines)
        logger.warning(f"[VisionService] Gemini Vision failed for '{filename}'. Falling back to Local OCR Engines.")
        return ""

gemini_vision_service = GeminiVisionService()
