from pydantic import BaseModel, Field

class VoiceOption(BaseModel):
    value: str
    label: str
    language: str

class VoicesResponse(BaseModel):
    voices: list[VoiceOption]

class TTSSynthesizeRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=1500, description="Synthesized text with strict length boundary")
    language_code: str = Field(default="en-US", max_length=10)
    voice_id: str | None = Field(default=None, max_length=50)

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
