from pydantic import BaseModel
from typing import Optional
import uuid

class SessionReportResponse(BaseModel):
    id: uuid.UUID
    session_id: uuid.UUID
    topics_covered: Optional[str] = ""
    topics_mastered: Optional[str] = ""
    topics_for_review: Optional[str] = ""
    quiz_total: int = 0
    quiz_correct: int = 0
    lesson_plan_progress: Optional[str] = ""
    key_takeaways: Optional[str] = ""
    suggested_next_steps: Optional[str] = ""
    duration_minutes: int = 0

    class Config:
        from_attributes = True
