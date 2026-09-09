import uuid
from datetime import datetime
from typing import Optional
from pydantic import BaseModel, ConfigDict, Field

class AppReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5, description="Rating from 1 to 5 stars")
    feedback_text: Optional[str] = Field(default=None, max_length=1500, description="Optional textual user feedback")
    session_id: Optional[uuid.UUID] = Field(default=None, description="Optional session UUID where feedback originated")

class AppReviewResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    rating: int
    feedback_text: Optional[str] = None
    session_id: Optional[uuid.UUID] = None
    created_at: datetime
    updated_at: datetime

class AppReviewStatusResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    has_reviewed: bool
    latest_rating: Optional[int] = None
    reviewed_at: Optional[datetime] = None
    review: Optional[AppReviewResponse] = None
