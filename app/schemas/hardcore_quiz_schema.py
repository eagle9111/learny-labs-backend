import uuid
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from app.schemas.quiz_schema import QuizStudentQuestionResponse, QuestionGradingResult


class HardcoreQuizLaunchRequest(BaseModel):
    quiz_ids: Optional[List[uuid.UUID]] = Field(
        default=None,
        description="Optional list of quiz IDs to filter question pool. If omitted or empty, includes all ready quizzes in the project."
    )
    session_ids: Optional[List[uuid.UUID]] = Field(
        default=None,
        description="Optional list of session IDs to filter question pool (for backwards compatibility)."
    )
    max_questions: int = Field(
        default=30,
        ge=1,
        le=50,
        description="Maximum number of randomized questions to challenge (capped at 30)"
    )


class HardcoreQuizSessionResponse(BaseModel):
    questions: List[QuizStudentQuestionResponse]
    total_available_questions: int
    covered_quiz_ids: List[uuid.UUID] = Field(default_factory=list)
    covered_session_ids: List[uuid.UUID] = Field(default_factory=list)
    is_unlocked: bool = True
    required_quizzes_count: int = 3
    current_quizzes_count: int = 3


class HardcoreQuizSubmitRequest(BaseModel):
    answers: Dict[str, Optional[str]] = Field(
        default_factory=dict,
        description="Map of question_id to selected option letter ('A', 'B', 'C', 'D') or null/empty if timed out"
    )
    seconds_elapsed: int = Field(default=0, ge=0)
    timed_out_question_ids: List[str] = Field(
        default_factory=list,
        description="List of question IDs where the timer expired before the student chose an answer"
    )
    unanswered_question_ids: List[str] = Field(
        default_factory=list,
        description="List of question IDs that were skipped or left unanswered during the challenge or upon early quit"
    )


class HardcoreQuizResultResponse(BaseModel):
    score: int
    total_questions: int
    percentage: float
    seconds_elapsed: int
    timed_out_count: int
    results: List[QuestionGradingResult]
