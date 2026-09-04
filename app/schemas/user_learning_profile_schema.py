from pydantic import BaseModel, ConfigDict, Field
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

    model_config = ConfigDict(from_attributes=True)

class UserLearningProfileUpdate(BaseModel):
    learning_style: Optional[LearningStyle] = None
    preferred_pace: Optional[PreferredPace] = None
    interests: Optional[str] = Field(None, max_length=1000)
    strengths: Optional[str] = Field(None, max_length=1000)
    weaknesses: Optional[str] = Field(None, max_length=1000)
    goals: Optional[str] = Field(None, max_length=1000)
