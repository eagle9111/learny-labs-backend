import os
import json
from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter()

class VoiceOption(BaseModel):
    value: str
    label: str
    language: str

class VoicesResponse(BaseModel):
    voices: list[VoiceOption]

@router.get("/voices", response_model=VoicesResponse)
async def get_available_voices():
    voices_list = []
    
    # Load Piper voices
    models_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../../models/piper"))
    if os.path.exists(models_dir):
        for filename in sorted(os.listdir(models_dir)):
            if filename.endswith(".onnx.json"):
                try:
                    with open(os.path.join(models_dir, filename), "r") as f:
                        config = json.load(f)
                        lang = config.get("language", {}).get("code", "unknown").split("_")[0]
                        # Exclude Piper Arabic voices
                        if lang.lower() == "ar":
                            continue
                            
                        voice_id = filename.replace(".onnx.json", "")
                        name = config.get("dataset", voice_id).title()
                        
                        gender_str = ""
                        gender = config.get("gender") or config.get("speaker_gender")
                        
                        if not gender:
                            known_genders = {
                                "carlfm": "Male",
                                "thorsten": "Male",
                                "lessac": "Female",
                                "upmc": "Female",
                                "kusal": "Male",
                                "sharvard": "Female",
                                "gilles": "Male",
                                "kerstin": "Female"
                            }
                            dataset_lower = name.lower()
                            if dataset_lower in known_genders:
                                gender = known_genders[dataset_lower]
                        
                        if gender:
                            gender_str = f" ({gender.title()})"
                        
                        voices_list.append(VoiceOption(
                            value=voice_id,
                            label=f"{name}{gender_str}",
                            language=lang.upper()
                        ))
                except Exception as e:
                    pass

    # Add premium edge-tts voices for Arabic
    voices_list.extend([
        VoiceOption(value="ar-SA-HamedNeural", label="Hamed (Male)", language="AR"),
        VoiceOption(value="ar-EG-SalmaNeural", label="Salma (Female)", language="AR"),
        VoiceOption(value="ar-AE-FatimaNeural", label="Fatima (Female)", language="AR"),
    ])

    return VoicesResponse(voices=voices_list)
