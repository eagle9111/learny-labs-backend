import os
import json
from fastapi import APIRouter, HTTPException, Request
from app.schemas.tts_schema import (
    VoicesResponse,
    VoiceOption,
    TTSSynthesizeRequest,
    TTSSynthesizeResponse,
    TTSLandingSamplesResponse,
)
from app.shared.services.tts_service import tts_service

router = APIRouter()


@router.get("/voices", response_model=VoicesResponse)
async def get_available_voices():
    voices_list = []

    # Premium Edge-TTS Female & Natural voices for Arabic
    voices_list.extend([
        VoiceOption(value="ar-EG-SalmaNeural", label="Salma (Female, Neural)", language="AR"),
        VoiceOption(value="ar-SA-ZariyahNeural", label="Zariyah (Female, Neural)", language="AR"),
        VoiceOption(value="ar-AE-FatimaNeural", label="Fatima (Female, Neural)", language="AR"),
        VoiceOption(value="ar-SA-HamedNeural", label="Hamed (Male, Neural)", language="AR"),
    ])

    # Load Piper voices
    models_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../models/piper"))
    if os.path.exists(models_dir):
        for filename in sorted(os.listdir(models_dir)):
            if filename.endswith(".onnx.json"):
                try:
                    with open(os.path.join(models_dir, filename), "r") as f:
                        config = json.load(f)
                        lang = config.get("language", {}).get("code", "unknown").split("_")[0]
                        # Exclude Piper Arabic from voice picker since Edge-TTS is primary
                        if lang.lower() == "ar":
                            continue

                        voice_id = filename.replace(".onnx.json", "")
                        name = config.get("dataset", voice_id).title()

                        gender_str = ""
                        gender = config.get("gender") or config.get("speaker_gender")

                        if not gender:
                            known_genders = {
                                "lessac": "Female",
                                "sharvard": "Female",
                                "upmc": "Female",
                                "kerstin": "Female",
                                "kusal": "Male",
                                "carlfm": "Male",
                                "thorsten": "Male",
                                "gilles": "Male",
                            }
                            dataset_lower = name.lower()
                            if dataset_lower in known_genders:
                                gender = known_genders[dataset_lower]

                        if gender:
                            gender_str = f" ({gender.title()})"

                        voices_list.append(
                            VoiceOption(
                                value=voice_id,
                                label=f"{name}{gender_str}",
                                language=lang.upper(),
                            )
                        )
                except Exception:
                    pass

    return VoicesResponse(voices=voices_list)


@router.get("/landing-samples", response_model=TTSLandingSamplesResponse)
async def get_landing_samples(request: Request):
    """
    Returns pre-synthesized or cached high-performance audio samples for the landing page showcase.
    Protected with per-IP rate-limiting.
    """
    client_ip = request.client.host if request.client else "anonymous"
    if not tts_service.check_rate_limit(f"samples:{client_ip}", max_requests=30, window_seconds=60.0):
        raise HTTPException(
            status_code=429,
            detail="Too many sample requests. Please wait a moment before trying again.",
        )

    samples = await tts_service.get_landing_samples()
    return TTSLandingSamplesResponse(samples=samples)


@router.post("/synthesize", response_model=TTSSynthesizeResponse)
async def synthesize_text(request_data: TTSSynthesizeRequest, request: Request):
    """
    Synthesize arbitrary text with high-speed in-memory audio caching and per-user spam rate-limiting.
    """
    client_ip = request.client.host if request.client else "anonymous"
    if not tts_service.check_rate_limit(f"synth:{client_ip}", max_requests=25, window_seconds=60.0):
        raise HTTPException(
            status_code=429,
            detail="Rate limit reached for TTS synthesis. Please wait a moment before sending more requests.",
        )

    audio_base64 = await tts_service.synthesize(
        text=request_data.text,
        language_code=request_data.language_code,
        gender=request_data.voice_id,
        use_cache=True,
    )
    if not audio_base64 or audio_base64 == "FALLBACK_TO_WEB_TTS":
        raise HTTPException(status_code=500, detail="Failed to synthesize audio")
    return TTSSynthesizeResponse(audio_base64=audio_base64)
