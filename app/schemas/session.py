import re
import html
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Optional, List, Any
from uuid import UUID
from datetime import datetime
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona

LANGUAGE_BCP47_MAP = {
    TutorLanguage.ENGLISH: "en-US",
    TutorLanguage.SPANISH: "es-ES",
    TutorLanguage.FRENCH: "fr-FR",
    TutorLanguage.GERMAN: "de-DE",
    TutorLanguage.ARABIC: "ar-SA",
}

def sanitize_session_text(v: Optional[str], field_name: str, max_len: int = 100) -> Optional[str]:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace only")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} exceeds maximum allowed length of {max_len} characters")
    if re.search(r'<\s*script|javascript\s*:|data\s*:\s*text\/html|<[^>]+>', cleaned, re.IGNORECASE):
        raise ValueError(f"{field_name} contains invalid or unsafe characters")
    return html.escape(cleaned)

class ProjectDocumentBase(BaseModel):
    filename: str
    size_bytes: int

class ProjectDocumentResponse(ProjectDocumentBase):
    id: UUID
    project_id: Optional[UUID] = None
    file_path: str
    
    model_config = ConfigDict(from_attributes=True)

class SessionBase(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    max_time_minutes: int = Field(default=15, ge=15, le=60)
    time_consumed_minutes: float = 0.0

class SessionCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100, description="Session name")
    max_time_minutes: int = Field(default=15, ge=15, le=60, description="Session time limit in minutes (min 15, max 60)")
    learning_goal: str = Field(..., min_length=1, max_length=1000, description="Session learning goal")

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        res = sanitize_session_text(v, "Session name", max_len=100)
        assert res is not None
        return res

    @field_validator('learning_goal')
    @classmethod
    def validate_learning_goal(cls, v: str) -> str:
        res = sanitize_session_text(v, "Learning goal", max_len=1000)
        assert res is not None
        return res

class SessionUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=100)
    time_consumed_minutes: Optional[float] = Field(None, ge=0.0)

    @field_validator('name')
    @classmethod
    def validate_update_name(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_session_text(v, "Session name", max_len=100)

class SessionResponse(BaseModel):
    id: UUID
    project_id: Optional[UUID] = None
    user_id: UUID
    created_at: datetime
    
    name: str = "Session"
    max_time_minutes: int = 15
    time_consumed_minutes: float = 0.0
    learning_goal: str = ""
    is_flagged: bool = False

    model_config = ConfigDict(from_attributes=True)

    @field_validator('name', mode='before')
    @classmethod
    def fallback_name(cls, v: Any) -> str:
        if not v or not str(v).strip():
            return "Session"
        return str(v)

    @field_validator('max_time_minutes', mode='before')
    @classmethod
    def fallback_max_time(cls, v: Any) -> int:
        if v is None:
            return 15
        try:
            return int(v)
        except (ValueError, TypeError):
            return 15

    @field_validator('time_consumed_minutes', mode='before')
    @classmethod
    def fallback_time_consumed(cls, v: Any) -> float:
        if v is None:
            return 0.0
        try:
            return float(v)
        except (ValueError, TypeError):
            return 0.0

    @field_validator('learning_goal', mode='before')
    @classmethod
    def fallback_learning_goal(cls, v: Any) -> str:
        if v is None:
            return ""
        return str(v)

    @field_validator('is_flagged', mode='before')
    @classmethod
    def fallback_is_flagged(cls, v: Any) -> bool:
        if v is None:
            return False
        return bool(v)

