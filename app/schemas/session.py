from pydantic import BaseModel, ConfigDict, computed_field
from typing import Optional, List
from uuid import UUID
from datetime import datetime
from app.models.session import PriorKnowledgeLevel, TutorLanguage, TutorPersona
from app.models.question_analyzer import Subject, GradeLevel, Curriculum
from app.schemas.question_analyzer import QuestionAnalyzerResponse

LANGUAGE_BCP47_MAP = {
    TutorLanguage.ENGLISH: "en-US",
    TutorLanguage.SPANISH: "es-ES",
    TutorLanguage.FRENCH: "fr-FR",
    TutorLanguage.GERMAN: "de-DE",
    TutorLanguage.ARABIC: "ar-SA",
}

class SessionDocumentBase(BaseModel):
    filename: str
    size_bytes: int

class SessionDocumentResponse(SessionDocumentBase):
    id: UUID
    session_id: UUID
    file_path: str
    
    model_config = ConfigDict(from_attributes=True)

class SessionBase(BaseModel):
    name: str
    prior_knowledge: PriorKnowledgeLevel = PriorKnowledgeLevel.NONE
    language: TutorLanguage = TutorLanguage.ENGLISH
    learning_goal: Optional[str] = None
    tutor_persona: Optional[TutorPersona] = TutorPersona.ENCOURAGING
    max_time_minutes: int = 15
    time_consumed_minutes: int = 0

class SessionCreate(SessionBase):
    document_ids: Optional[List[UUID]] = None
    subject: Optional[Subject] = None
    grade_level: Optional[GradeLevel] = None
    curriculum: Optional[Curriculum] = None

class SessionUpdate(BaseModel):
    name: Optional[str] = None
    learning_goal: Optional[str] = None
    time_consumed_minutes: Optional[int] = None
    document_ids: Optional[List[UUID]] = None
    prior_knowledge: Optional[PriorKnowledgeLevel] = None
    language: Optional[TutorLanguage] = None
    tutor_persona: Optional[TutorPersona] = None

class SessionResponse(SessionBase):
    id: UUID
    user_id: UUID
    created_at: datetime
    
    @computed_field  # type: ignore
    @property
    def language_code(self) -> str:
        return LANGUAGE_BCP47_MAP.get(self.language, "en-US")

    model_config = ConfigDict(from_attributes=True)
