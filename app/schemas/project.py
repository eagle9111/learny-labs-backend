from pydantic import BaseModel, ConfigDict, Field, model_validator
from typing import Optional, List
from uuid import UUID
from datetime import datetime
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona, TokenManagementLevel
from app.schemas.session import SessionResponse, ProjectDocumentResponse

class ProjectBase(BaseModel):
    name: str
    prior_knowledge: PriorKnowledgeLevel
    language: TutorLanguage
    tutor_persona: TutorPersona

class ProjectCreate(ProjectBase):
    document_ids: Optional[List[UUID]] = None
    subject: str
    grade_level: str
    curriculum: str
    tutor_voice: Optional[str] = "MALE"
    max_tokens_level: Optional[TokenManagementLevel] = TokenManagementLevel.MEDIUM
    ping_timeout_seconds: Optional[int] = Field(default=8, ge=8, le=30)
    session_timeout_seconds: Optional[int] = Field(default=25, ge=24, le=100)

    @model_validator(mode='after')
    def validate_timeouts(self):
        if self.ping_timeout_seconds is not None and self.session_timeout_seconds is not None:
            if self.session_timeout_seconds < self.ping_timeout_seconds * 3:
                raise ValueError("Session timeout must be at least 3 times the ping timeout")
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
    max_tokens_level: Optional[TokenManagementLevel] = None
    ping_timeout_seconds: Optional[int] = Field(default=None, ge=8, le=30)
    session_timeout_seconds: Optional[int] = Field(default=None, ge=24, le=100)
    document_ids: Optional[List[UUID]] = None

class ProjectResponse(ProjectBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime
    
    subject: Optional[str] = None
    grade_level: Optional[str] = None
    curriculum: Optional[str] = None
    tutor_voice: str
    max_tokens_level: TokenManagementLevel
    ping_timeout_seconds: int
    session_timeout_seconds: int
    
    sessions: List[SessionResponse] = []

    model_config = ConfigDict(from_attributes=True)
