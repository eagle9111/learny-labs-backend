from pydantic import BaseModel, ConfigDict
from typing import Optional, List
from uuid import UUID
from datetime import datetime
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona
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

class ProjectUpdate(BaseModel):
    name: Optional[str] = None
    prior_knowledge: Optional[PriorKnowledgeLevel] = None
    language: Optional[TutorLanguage] = None
    tutor_persona: Optional[TutorPersona] = None
    subject: Optional[str] = None
    grade_level: Optional[str] = None
    curriculum: Optional[str] = None
    document_ids: Optional[List[UUID]] = None

class ProjectResponse(ProjectBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    updated_at: datetime
    
    subject: Optional[str] = None
    grade_level: Optional[str] = None
    curriculum: Optional[str] = None
    
    sessions: List[SessionResponse] = []

    model_config = ConfigDict(from_attributes=True)
