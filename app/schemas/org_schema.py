import uuid
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict, field_validator
import re
from app.common.enums import OrgUserRole, OrgUserStatus

class CreateOrgUserRequest(BaseModel):
    full_name: str = Field(..., min_length=1, max_length=100)
    username: str = Field(..., min_length=2, max_length=30)
    password: str = Field(..., min_length=8, max_length=128)
    role: OrgUserRole = OrgUserRole.STUDENT

    @field_validator('username')
    @classmethod
    def validate_username(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if not re.match(r'^[a-z0-9._-]+$', cleaned):
            raise ValueError('Username can only contain lowercase letters, numbers, dots, dashes, and underscores')
        return cleaned

    @field_validator('password')
    @classmethod
    def validate_password(cls, v: str) -> str:
        if len(v) < 8:
            raise ValueError('Password must be at least 8 characters')
        if len(v) > 128:
            raise ValueError('Password cannot exceed 128 characters')
        return v


class UpdateOrgUserRequest(BaseModel):
    full_name: str | None = Field(None, min_length=1, max_length=100)
    role: OrgUserRole | None = None
    password: str | None = Field(None, min_length=8, max_length=128)


class ToggleUserStatusRequest(BaseModel):
    is_active: bool


class OrgUserResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None = None
    pic: str | None = None
    is_active: bool
    role: OrgUserRole
    password: str | None = None
    total_sessions: int = 0
    total_study_minutes: float = 0.0
    projects_count: int = 0
    created_at: datetime | None = None

    model_config = ConfigDict(from_attributes=True)


class OrgUsersListResponse(BaseModel):
    users: list[OrgUserResponse]
    total_count: int
    active_count: int
    disabled_count: int
    max_students: int
    current_students_count: int


class ActivityTrendItem(BaseModel):
    date: str
    sessions_count: int
    study_minutes: float


class TopicMetricItem(BaseModel):
    topic: str
    student_count: int


class OrgAnalyticsOverviewResponse(BaseModel):
    total_students: int
    active_students: int
    disabled_students: int
    max_students: int
    total_sessions: int
    total_study_hours: float
    average_quiz_accuracy: float
    total_quizzes_taken: int
    activity_trends: list[ActivityTrendItem]
    top_mastered_topics: list[TopicMetricItem]
    topics_needing_review: list[TopicMetricItem]


class SessionHistoryItem(BaseModel):
    session_id: uuid.UUID
    session_name: str
    project_name: str | None = None
    created_at: datetime
    duration_minutes: float
    quiz_score: str | None = None
    topics_covered: list[str] = []
    topics_mastered: list[str] = []


class StudentDetailAnalyticsResponse(BaseModel):
    student: OrgUserResponse
    total_sessions: int
    total_study_minutes: float
    total_quizzes_taken: int
    quiz_accuracy_percentage: float
    topics_mastered: list[str]
    topics_covered: list[str]
    topics_for_review: list[str]
    recent_sessions: list[SessionHistoryItem]
    learning_style: str | None = None
    preferred_pace: str | None = None
    teaching_approach: str | None = None


class PublicInstitutionItem(BaseModel):
    id: uuid.UUID
    name: str
    slug: str
    logo_url: str | None = None
    website_url: str | None = None
    students_count: int = 0
    created_at: datetime | None = None


class PublicInstitutionsResponse(BaseModel):
    institutions: list[PublicInstitutionItem]
    total: int = 0
    page: int = 1
    page_size: int = 50
    total_pages: int = 1



