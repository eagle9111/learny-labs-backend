import uuid
from datetime import datetime
from pydantic import BaseModel, ConfigDict

class SessionBoardNoteResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    note_index: int
    content: str
    created_at: datetime
