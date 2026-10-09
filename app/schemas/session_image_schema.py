from pydantic import BaseModel, ConfigDict, Field
from uuid import UUID
from datetime import datetime
from typing import Optional


class SessionImageResponse(BaseModel):
    id: UUID
    session_id: UUID
    title: str
    image_url: str
    status: str = "success"
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class DeleteBatchImagesRequest(BaseModel):
    image_ids: list[UUID] = Field(..., max_length=100)


class PaginatedSessionImagesResponse(BaseModel):
    items: list[SessionImageResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


