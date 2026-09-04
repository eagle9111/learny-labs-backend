import logging
from typing import List, Dict, Any, Optional
from uuid import UUID
from fastapi import BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.project import Project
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
from app.agents.quiz_agent.services.quiz_access_service import QuizAccessService
from app.agents.quiz_agent.services.quiz_crud_service import QuizCrudService
from app.agents.quiz_agent.services.quiz_grading_service import QuizGradingService
from app.agents.quiz_agent.services.hardcore_quiz_service import HardcoreQuizService
from app.agents.quiz_agent.services.quiz_generator_service import QuizGeneratorService

logger = logging.getLogger(__name__)


class QuizService:
    """
    Unified entry point and orchestrator for quiz operations.
    Delegates focused responsibilities to specialized sub-services:
    - QuizAccessService: Security, ownership & parameter validation
    - QuizCrudService: Project quiz CRUD operations & options
    - QuizGradingService: Test delivery, autosave & submission grading
    - HardcoreQuizService: Speed challenge pool generation & evaluation
    - QuizGeneratorService: AI prompt construction & question generation
    """

    verify_project_access = staticmethod(QuizAccessService.verify_project_access)

    get_quiz_options = staticmethod(QuizCrudService.get_quiz_options)
    create_quiz = staticmethod(QuizCrudService.create_quiz)
    list_project_quizzes = staticmethod(QuizCrudService.list_project_quizzes)
    get_quiz_details = staticmethod(QuizCrudService.get_quiz_details)
    delete_quiz = staticmethod(QuizCrudService.delete_quiz)
    retry_quiz = staticmethod(QuizCrudService.retry_quiz)
    continue_quiz = staticmethod(QuizCrudService.continue_quiz)

    get_quiz_for_taking = staticmethod(QuizGradingService.get_quiz_for_taking)
    save_quiz_progress = staticmethod(QuizGradingService.save_quiz_progress)
    submit_quiz_answers = staticmethod(QuizGradingService.submit_quiz_answers)

    get_hardcore_quiz_pool = staticmethod(HardcoreQuizService.get_hardcore_quiz_pool)
    grade_hardcore_quiz = staticmethod(HardcoreQuizService.grade_hardcore_quiz)
