from pydantic import BaseModel
from uuid import UUID
from typing import List
from app.schemas.question_analyzer import QuestionAnalyzerResponse

class GoogleLoginRequest(BaseModel):
    token: str

class UserResponse(BaseModel):
    id: UUID
    email: str
    full_name: str | None = None
    pic: str | None = None
    question_analyzers: List[QuestionAnalyzerResponse] = []

    class Config:
        from_attributes = True

class LoginResponse(BaseModel):
    message: str = "Successfully logged in"
    user: UserResponse
