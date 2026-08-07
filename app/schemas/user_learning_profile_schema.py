from pydantic import BaseModel
from typing import Optional
import uuid
from app.common.enums import LearningStyle, PreferredPace

class UserLearningProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    learning_style: LearningStyle
    preferred_pace: PreferredPace
    interests: Optional[str] = ""
    strengths: Optional[str] = ""
    weaknesses: Optional[str] = ""
    goals: Optional[str] = ""

    class Config:
        from_attributes = True

class UserLearningProfileUpdate(BaseModel):
    learning_style: Optional[LearningStyle] = None
    preferred_pace: Optional[PreferredPace] = None
    interests: Optional[str] = None
    strengths: Optional[str] = None
    weaknesses: Optional[str] = None
    goals: Optional[str] = None
