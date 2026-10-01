import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict

from typing import List

class SessionTranscriptResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    sender: str
    text: str
    created_at: datetime

class PaginatedSessionTranscriptsResponse(BaseModel):
    items: List[SessionTranscriptResponse]
    total: int
    page: int
    page_size: int

