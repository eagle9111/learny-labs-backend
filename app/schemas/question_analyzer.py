from pydantic import BaseModel, ConfigDict
from typing import Optional
from uuid import UUID
from datetime import datetime
from app.models.question_analyzer import Subject, GradeLevel, Curriculum

class QuestionAnalyzerBase(BaseModel):
    subject: Optional[Subject] = None
    grade_level: Optional[GradeLevel] = None
    curriculum: Optional[Curriculum] = None
    learning_objectives: Optional[str] = None
    is_determined: bool = False

class QuestionAnalyzerCreate(QuestionAnalyzerBase):
    user_id: UUID
    session_id: Optional[UUID] = None

class QuestionAnalyzerUpdate(BaseModel):
    subject: Optional[Subject] = None
    grade_level: Optional[GradeLevel] = None
    curriculum: Optional[Curriculum] = None
    learning_objectives: Optional[str] = None
    is_determined: Optional[bool] = None

class QuestionAnalyzerResponse(QuestionAnalyzerBase):
    id: UUID
    user_id: UUID
    session_id: Optional[UUID] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
