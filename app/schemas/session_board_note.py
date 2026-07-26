import uuid
from datetime import datetime
from pydantic import BaseModel

class SessionBoardNoteResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    note_index: int
    content: str
    created_at: datetime

    class Config:
        from_attributes = True
