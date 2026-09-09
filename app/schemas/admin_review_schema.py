import uuid
from datetime import datetime
from typing import List, Optional
from pydantic import BaseModel, ConfigDict, Field
from app.common.enums import AdminReviewRatingFilter, AdminReviewSortBy


class AdminReviewItemResponse(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_name: str
    user_email: str
    user_pic: Optional[str] = None
    rating: int = Field(..., ge=1, le=5)
    feedback_text: Optional[str] = None
    session_id: Optional[uuid.UUID] = None
    session_name: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminReviewListResponse(BaseModel):
    items: List[AdminReviewItemResponse]
    total: int
    page: int
    page_size: int
    total_pages: int
    average_rating: float
    rating_breakdown: dict[int, int]  # {5: count, 4: count, ...}

    model_config = ConfigDict(from_attributes=True)
