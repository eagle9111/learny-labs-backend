from typing import List, Dict, Any, cast
from uuid import UUID
from fastapi import APIRouter, Depends, BackgroundTasks, status, Request
from app.core.rate_limiter import limiter
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.schemas.quiz_schema import (
    CreateQuizRequest,
    QuizResponse,
    QuizSummaryResponse,
    QuizOptionsResponse,
    QuizTakeResponse,
    SaveQuizProgressRequest,
    QuizSubmitRequest,
    QuizSubmissionResultResponse,
)
from app.schemas.hardcore_quiz_schema import (
    HardcoreQuizLaunchRequest,
    HardcoreQuizSessionResponse,
    HardcoreQuizSubmitRequest,
    HardcoreQuizResultResponse,
)
from app.agents.quiz_agent.services.quiz_service import QuizService

router = APIRouter()


@router.get("/{project_id}/quizzes/options", response_model=QuizOptionsResponse)
@limiter.limit("30/minute")
async def get_quiz_options(
    request: Request,
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Returns available filter configurations, difficulty enums, and boundaries for MCQ quizzes.
    """
    return await QuizService.get_quiz_options(
        db=db,
        project_id=project_id,
        user_id=cast(UUID, current_user.id),
    )


@router.post("/{project_id}/quizzes", response_model=QuizSummaryResponse, status_code=status.HTTP_201_CREATED)
async def create_project_quiz(
    project_id: UUID,
    payload: CreateQuizRequest,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Creates a new quiz record and triggers asynchronous generation in the background.
    Returns immediately with status 'generating' so the frontend can display real-time loaders.
    """
    return await QuizService.create_quiz(
        db=db,
        project_id=project_id,
        user_id=cast(UUID, current_user.id),
        payload=payload,
        background_tasks=background_tasks,
    )


@router.get("/{project_id}/quizzes", response_model=List[QuizSummaryResponse])
@limiter.limit("30/minute")
async def list_project_quizzes(
    request: Request,
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Lists all MCQ quizzes created for a project.
    """
    return await QuizService.list_project_quizzes(
        db=db,
        project_id=project_id,
        user_id=cast(UUID, current_user.id),
    )


@router.get("/{project_id}/quizzes/{quiz_id}/take", response_model=QuizTakeResponse)
@limiter.limit("20/minute")
async def get_quiz_for_taking(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Anti-cheat student-facing test retrieval.
    Strictly omits correct_option_id and explanation from questions so students cannot inspect network payload to cheat.
    """
    return await QuizService.get_quiz_for_taking(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
    )


@router.patch("/{project_id}/quizzes/{quiz_id}/progress")
@router.post("/{project_id}/quizzes/{quiz_id}/progress")
@limiter.limit("60/minute")
async def save_quiz_progress(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    payload: SaveQuizProgressRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Persists student in-progress selected answers and elapsed timer to the database.
    """
    return await QuizService.save_quiz_progress(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
        payload=payload,
    )


@router.post("/{project_id}/quizzes/{quiz_id}/submit", response_model=QuizSubmissionResultResponse)
@limiter.limit("10/minute")
async def submit_quiz_answers(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    submission: QuizSubmitRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Submits student answers for grading.
    Validates answers securely against stored questions in the database,
    computes score, and returns detailed results and explanations.
    """
    return await QuizService.submit_quiz_answers(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
        submission=submission,
    )


@router.get("/{project_id}/quizzes/{quiz_id}", response_model=QuizResponse)
@limiter.limit("30/minute")
async def get_project_quiz_details(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieves full details of a specific quiz, including questions and answers (for review or admin).
    """
    return await QuizService.get_quiz_details(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
    )


@router.delete("/{project_id}/quizzes/{quiz_id}", status_code=status.HTTP_200_OK)
@limiter.limit("10/minute")
async def delete_project_quiz(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Deletes a specific quiz and all its associated questions.
    """
    return await QuizService.delete_quiz(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
    )


@router.post("/{project_id}/quizzes/{quiz_id}/retry", response_model=QuizSummaryResponse)
@limiter.limit("5/minute")
async def retry_project_quiz(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Retries generating questions for a failed or pending quiz.
    """
    return await QuizService.retry_quiz(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
        background_tasks=background_tasks,
    )


@router.post("/{project_id}/quizzes/{quiz_id}/continue", response_model=QuizSummaryResponse)
@limiter.limit("20/minute")
async def continue_project_quiz(
    request: Request,
    project_id: UUID,
    quiz_id: UUID,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Continues generating questions when existing question count is less than max_questions (e.g. 143 < 150).
    Appends the missing questions seamlessly in the background without affecting existing questions.
    """
    return await QuizService.continue_quiz(
        db=db,
        project_id=project_id,
        quiz_id=quiz_id,
        user_id=cast(UUID, current_user.id),
        background_tasks=background_tasks,
    )


@router.post("/{project_id}/quizzes/hardcore/pool", response_model=HardcoreQuizSessionResponse)
@limiter.limit("10/minute")
async def get_hardcore_quiz_pool(
    request: Request,
    project_id: UUID,
    payload: HardcoreQuizLaunchRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Assembles and shuffles up to 50 questions for a Hardcore challenge from ready project quizzes.
    Enforces a minimum requirement of 3 ready MCQ quizzes.
    """
    return await QuizService.get_hardcore_quiz_pool(
        db=db,
        project_id=project_id,
        user_id=cast(UUID, current_user.id),
        payload=payload,
    )


@router.post("/{project_id}/quizzes/hardcore/grade", response_model=HardcoreQuizResultResponse)
@limiter.limit("10/minute")
async def grade_hardcore_quiz(
    request: Request,
    project_id: UUID,
    submission: HardcoreQuizSubmitRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """
    Grades a completed Hardcore quiz challenge, evaluating correct/wrong/timed-out questions
    and returning full pedagogical explanations.
    """
    return await QuizService.grade_hardcore_quiz(
        db=db,
        project_id=project_id,
        user_id=cast(UUID, current_user.id),
        submission=submission,
    )
