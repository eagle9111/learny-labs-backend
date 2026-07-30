from pydantic import BaseModel, ConfigDict, model_validator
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

class ProjectDocumentBase(BaseModel):
    filename: str
    size_bytes: int

class ProjectDocumentResponse(ProjectDocumentBase):
    id: UUID
    project_id: Optional[UUID] = None
    file_path: str
    
    model_config = ConfigDict(from_attributes=True)

class SessionBase(BaseModel):
    name: str
    max_time_minutes: int = 15
    time_consumed_minutes: int = 0

class SessionCreate(BaseModel):
    name: str
    max_time_minutes: int = 15
    learning_goal: Optional[str] = None
    custom_prompt: Optional[str] = None

class SessionUpdate(BaseModel):
    name: Optional[str] = None
    max_time_minutes: Optional[int] = None
    time_consumed_minutes: Optional[int] = None
    learning_goal: Optional[str] = None
    custom_prompt: Optional[str] = None

class SessionResponse(SessionBase):
    id: UUID
    project_id: Optional[UUID] = None
    user_id: UUID
    created_at: datetime
    
    learning_goal: Optional[str] = None
    custom_prompt: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)
