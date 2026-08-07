from pydantic import BaseModel
from typing import Optional
import uuid
from app.common.enums import (
    FrustrationTolerance,
    AttentionSpan,
    MotivationLevel,
    FeedbackStyle,
    CommunicationStyle,
)

class UserPersonaProfileResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    understanding_confidence: int
    frustration_tolerance: FrustrationTolerance
    attention_span: AttentionSpan
    motivation_level: MotivationLevel
    preferred_feedback_style: FeedbackStyle
    communication_style: CommunicationStyle
    custom_observations: Optional[str] = ""

    class Config:
        from_attributes = True

class UserPersonaProfileUpdate(BaseModel):
    understanding_confidence: Optional[int] = None
    frustration_tolerance: Optional[FrustrationTolerance] = None
    attention_span: Optional[AttentionSpan] = None
    motivation_level: Optional[MotivationLevel] = None
    preferred_feedback_style: Optional[FeedbackStyle] = None
    communication_style: Optional[CommunicationStyle] = None
    custom_observations: Optional[str] = None
