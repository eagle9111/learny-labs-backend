from typing import Optional, List, Dict, Any
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field
from app.common.enums import QuizDifficulty, QuizStatus


class QuizOptionSchema(BaseModel):
    id: str
    text: str


class QuizQuestionResponse(BaseModel):
    id: UUID
    quiz_id: UUID
    question_order: int
    question_text: str
    options: List[Dict[str, Any]]
    correct_option_id: str
    explanation: str
    difficulty: Optional[str] = None
    topic: Optional[str] = None
    estimated_seconds: int = 60
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class CreateQuizRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120, description="Title of the quiz")
    prompt: str = Field(..., min_length=1, max_length=1000, description="Focus topic or concepts to cover")
    max_questions: int = Field(default=10, ge=10, le=200, description="Total number of questions to generate (10 to 200)")
    difficulty: QuizDifficulty = Field(default=QuizDifficulty.MEDIUM, description="Difficulty level")
    curriculum: Optional[str] = Field(default=None, max_length=100, description="Academic curriculum")
    language: Optional[str] = Field(default=None, max_length=50, description="Quiz language")
    grade_level: Optional[str] = Field(default=None, max_length=100, description="Target grade or academic level")
    session_id: Optional[UUID] = Field(default=None, description="Optional single session context (maximum 1 session)")
    document_ids: Optional[List[UUID]] = Field(default=None, max_length=1, description="Optional document id for grounding (maximum 1 document)")


class QuizSummaryResponse(BaseModel):
    id: UUID
    project_id: Optional[UUID] = None
    title: str
    prompt: str
    difficulty: QuizDifficulty
    curriculum: Optional[str] = None
    language: Optional[str] = None
    grade_level: Optional[str] = None
    max_questions: int
    total_questions: int = 0
    estimated_total_seconds: Optional[int] = None
    status: QuizStatus
    is_completed: bool = False
    has_completed_once: bool = False
    score: Optional[int] = None
    percentage: Optional[float] = None
    context_session_id: Optional[UUID] = None
    error_message: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QuizResponse(BaseModel):
    id: UUID
    project_id: Optional[UUID] = None
    title: str
    prompt: str
    difficulty: QuizDifficulty
    curriculum: Optional[str] = None
    language: Optional[str] = None
    grade_level: Optional[str] = None
    max_questions: int
    total_questions: int = 0
    estimated_total_seconds: Optional[int] = None
    status: QuizStatus
    is_completed: bool = False
    has_completed_once: bool = False
    score: Optional[int] = None
    percentage: Optional[float] = None
    context_session_id: Optional[UUID] = None
    error_message: Optional[str] = None
    questions: List[QuizQuestionResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class QuizStudentQuestionResponse(BaseModel):
    """
    Anti-cheat student-facing question schema.
    Explicitly omits correct_option_id and explanation so answers cannot be inspected in the client.
    """
    id: UUID
    quiz_id: UUID
    question_order: int
    question_text: str
    options: List[Dict[str, Any]]
    difficulty: Optional[str] = None
    topic: Optional[str] = None
    estimated_seconds: int = 60

    model_config = ConfigDict(from_attributes=True)


class QuestionGradingResult(BaseModel):
    question_id: UUID
    question_order: int
    question_text: str
    options: List[Dict[str, Any]]
    selected_option_id: Optional[str] = None
    correct_option_id: str
    is_correct: bool
    explanation: str
    topic: Optional[str] = None
    estimated_seconds: int = 60


class QuizSubmissionResultResponse(BaseModel):
    quiz_id: UUID
    score: int
    total_questions: int
    percentage: float
    results: List[QuestionGradingResult]


class QuizTakeResponse(BaseModel):
    """
    Student-facing test-taking payload without answer keys.
    """
    id: UUID
    project_id: Optional[UUID] = None
    title: str
    prompt: str
    difficulty: QuizDifficulty
    curriculum: Optional[str] = None
    language: Optional[str] = None
    grade_level: Optional[str] = None
    max_questions: int
    total_questions: int = 0
    estimated_total_seconds: Optional[int] = None
    status: QuizStatus
    is_completed: bool = False
    has_completed_once: bool = False
    score: Optional[int] = None
    percentage: Optional[float] = None
    saved_answers: Dict[str, str] = Field(default_factory=dict)
    seconds_elapsed: int = 0
    questions: List[QuizStudentQuestionResponse] = []
    submission_result: Optional[QuizSubmissionResultResponse] = None
    created_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class SaveQuizProgressRequest(BaseModel):
    answers: Dict[str, str] = Field(default_factory=dict, description="Map of question_id to selected option ID ('A', 'B', 'C', 'D')")
    seconds_elapsed: int = Field(default=0, ge=0, description="Elapsed practice time in seconds")
    reset_completion: bool = Field(default=False, description="Reset is_completed state on retake")


class QuizSubmitRequest(BaseModel):
    """
    Submission payload where keys are question IDs and values are selected option IDs ('A', 'B', 'C', 'D').
    """
    answers: Dict[str, str] = Field(..., description="Map of question_id (UUID string) to selected option ID ('A', 'B', 'C', 'D')")
    seconds_elapsed: Optional[int] = Field(default=0, ge=0, description="Final elapsed practice time in seconds")


class QuizOptionsResponse(BaseModel):
    difficulties: List[str]
    min_questions: int = 10
    max_questions: int = 200
    statuses: List[str]

