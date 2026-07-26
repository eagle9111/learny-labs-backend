import uuid
from datetime import datetime
from pydantic import BaseModel

class SessionTranscriptResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    sender: str
    text: str
    created_at: datetime

    class Config:
        from_attributes = True
