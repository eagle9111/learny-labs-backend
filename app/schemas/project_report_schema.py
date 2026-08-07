from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime
from uuid import UUID

class SessionReportSummary(BaseModel):
    session_id: UUID
    session_name: str
    created_at: datetime
    duration_minutes: int
    topics_covered: str
    topics_mastered: str
    topics_pending: str
    topics_for_review: str
    key_takeaways: str
    suggested_next_steps: str
    quiz_total: int
    quiz_correct: int
    summary: str
    greeting_context: str

class LearningProfileSchema(BaseModel):
    learning_style: str
    preferred_pace: str
    interests: str
    strengths: str
    weaknesses: str
    goals: str

class ProjectReportSummary(BaseModel):
    total_sessions: int
    total_time_minutes: int
    total_quizzes: int
    total_correct: int
    avg_accuracy_percentage: float
    topics_mastered_count: int

class ProjectReportResponse(BaseModel):
    summary: ProjectReportSummary
    learning_profile: Optional[LearningProfileSchema] = None
    misconceptions: List[str]
    session_reports: List[SessionReportSummary]
