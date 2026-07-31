import uuid
from datetime import datetime
from pydantic import BaseModel

from typing import List

class SessionTranscriptResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    sender: str
    text: str
    created_at: datetime

    class Config:
        from_attributes = True

class PaginatedSessionTranscriptsResponse(BaseModel):
    items: List[SessionTranscriptResponse]
    total: int
    page: int
    page_size: int

