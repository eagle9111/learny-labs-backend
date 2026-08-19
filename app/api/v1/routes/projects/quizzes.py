from typing import List, Dict, Any, cast
from uuid import UUID
from fastapi import APIRouter, Depends, BackgroundTasks, status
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
from app.agents.quiz_agent.services.quiz_service import QuizService

router = APIRouter()


@router.get("/{project_id}/quizzes/options", response_model=QuizOptionsResponse)
async def get_quiz_options(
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
async def list_project_quizzes(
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
async def get_quiz_for_taking(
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
async def save_quiz_progress(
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
async def submit_quiz_answers(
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
async def get_project_quiz_details(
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
async def delete_project_quiz(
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
