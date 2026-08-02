from pydantic import BaseModel, ConfigDict
from uuid import UUID
from datetime import datetime
from typing import Optional


class SessionImageResponse(BaseModel):
    id: UUID
    session_id: UUID
    title: str
    image_url: str
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class DeleteBatchImagesRequest(BaseModel):
    image_ids: list[UUID]


class PaginatedSessionImagesResponse(BaseModel):
    items: list[SessionImageResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


