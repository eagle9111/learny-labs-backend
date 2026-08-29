from pydantic import BaseModel

class VoiceOption(BaseModel):
    value: str
    label: str
    language: str

class VoicesResponse(BaseModel):
    voices: list[VoiceOption]

class TTSSynthesizeRequest(BaseModel):
    text: str
    language_code: str = "en-US"
    voice_id: str | None = None

class TTSSynthesizeResponse(BaseModel):
    audio_base64: str

class TTSLandingSampleItem(BaseModel):
    language: str
    tutor_name: str
    voice_name: str
    transcript: str
    audio_base64: str

class TTSLandingSamplesResponse(BaseModel):
    samples: dict[str, TTSLandingSampleItem]
