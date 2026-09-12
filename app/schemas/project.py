import re
import html
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Optional, List, Any
from uuid import UUID
from datetime import datetime
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona
from app.schemas.session import SessionResponse, ProjectDocumentResponse

def sanitize_text(v: Optional[str], field_name: str, max_len: int = 100) -> Optional[str]:
    if v is None:
        return None
    cleaned = v.strip()
    if not cleaned:
        raise ValueError(f"{field_name} cannot be empty or whitespace only")
    if len(cleaned) > max_len:
        raise ValueError(f"{field_name} exceeds maximum allowed length of {max_len} characters")
    # Disallow script tags, javascript: protocols, and sanitize HTML entities
    if re.search(r'<\s*script|javascript\s*:|data\s*:\s*text\/html|<[^>]+>', cleaned, re.IGNORECASE):
        raise ValueError(f"{field_name} contains invalid or unsafe characters")
    return html.escape(cleaned)

class ProjectBase(BaseModel):
    name: str = "Untitled Project"
    prior_knowledge: PriorKnowledgeLevel = PriorKnowledgeLevel.NONE
    language: TutorLanguage = TutorLanguage.ENGLISH
    tutor_persona: Optional[TutorPersona] = TutorPersona.ENCOURAGING


class ProjectCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    prior_knowledge: PriorKnowledgeLevel
    language: TutorLanguage
    tutor_persona: TutorPersona
    document_ids: Optional[List[UUID]] = None
    subject: str = Field(..., min_length=1, max_length=100)
    grade_level: str = Field(..., min_length=1, max_length=100)
    curriculum: str = Field(..., min_length=1, max_length=100)
    tutor_voice: Optional[str] = None
    ping_timeout_seconds: Optional[int] = Field(default=30, ge=30, le=300)
    session_timeout_seconds: Optional[int] = Field(default=100, ge=100, le=900)
    vad_interruption: Optional[bool] = True

    @field_validator('name')
    @classmethod
    def validate_name(cls, v: str) -> str:
        res = sanitize_text(v, "Project name", max_len=100)
        assert res is not None
        return res

    @field_validator('subject')
    @classmethod
    def validate_subject(cls, v: str) -> str:
        res = sanitize_text(v, "Subject", max_len=100)
        assert res is not None
        return res

    @field_validator('grade_level')
    @classmethod
    def validate_grade_level(cls, v: str) -> str:
        res = sanitize_text(v, "Grade level", max_len=100)
        assert res is not None
        return res

    @field_validator('curriculum')
    @classmethod
    def validate_curriculum(cls, v: str) -> str:
        res = sanitize_text(v, "Curriculum", max_len=100)
        assert res is not None
        return res

    @model_validator(mode='after')
    def validate_timeouts(self):
        if self.ping_timeout_seconds is not None and self.session_timeout_seconds is not None:
            if self.session_timeout_seconds <= self.ping_timeout_seconds:
                raise ValueError("Session timeout must be greater than ping timeout")
        return self

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    prior_knowledge: Optional[PriorKnowledgeLevel] = None
    language: Optional[TutorLanguage] = None
    tutor_persona: Optional[TutorPersona] = None
    subject: Optional[str] = None
    grade_level: Optional[str] = None
    curriculum: Optional[str] = None
    tutor_voice: Optional[str] = None
    ping_timeout_seconds: Optional[int] = Field(default=None, ge=30, le=300)
    session_timeout_seconds: Optional[int] = Field(default=None, ge=100, le=900)
    vad_interruption: Optional[bool] = None
    document_ids: Optional[List[UUID]] = None

    @field_validator('name')
    @classmethod
    def validate_update_name(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_text(v, "Project name", max_len=100)

    @field_validator('subject')
    @classmethod
    def validate_update_subject(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_text(v, "Subject", max_len=100)

    @field_validator('grade_level')
    @classmethod
    def validate_update_grade_level(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_text(v, "Grade level", max_len=100)

    @field_validator('curriculum')
    @classmethod
    def validate_update_curriculum(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_text(v, "Curriculum", max_len=100)

class ProjectResponse(ProjectBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime
    
    name: str = "Untitled Project"
    subject: Optional[str] = None
    grade_level: Optional[str] = None
    curriculum: Optional[str] = None
    tutor_voice: str = "en_US-kusal-medium"
    ping_timeout_seconds: int = 20
    session_timeout_seconds: int = 100
    vad_interruption: bool = True
    
    sessions: List[SessionResponse] = []

    model_config = ConfigDict(from_attributes=True)

    @field_validator('name', mode='before')
    @classmethod
    def fallback_name(cls, v: Any) -> str:
        if not v or not str(v).strip():
            return "Untitled Project"
        return str(v)

    @field_validator('tutor_persona', mode='before')
    @classmethod
    def fallback_persona(cls, v: Any) -> Any:
        if v is None:
            return TutorPersona.ENCOURAGING
        return v

    @field_validator('tutor_voice', mode='before')
    @classmethod
    def fallback_voice(cls, v: Any) -> str:
        if not v or not str(v).strip():
            return "en_US-kusal-medium"
        return str(v)

    @field_validator('ping_timeout_seconds', mode='before')
    @classmethod
    def fallback_ping(cls, v: Any) -> int:
        if v is None:
            return 20
        return int(v)

    @field_validator('session_timeout_seconds', mode='before')
    @classmethod
    def fallback_timeout(cls, v: Any) -> int:
        if v is None:
            return 100
        return int(v)

    @field_validator('vad_interruption', mode='before')
    @classmethod
    def fallback_vad(cls, v: Any) -> bool:
        if v is None:
            return True
        return bool(v)

