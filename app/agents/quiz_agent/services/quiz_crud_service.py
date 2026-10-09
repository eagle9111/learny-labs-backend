import logging
from typing import List, Dict, Any, Optional, cast
from uuid import UUID
from datetime import datetime, timezone
from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.user import User
from app.models.project import Project
from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import (
    CreateQuizRequest,
    QuizResponse,
    QuizSummaryResponse,
    QuizOptionsResponse,
    QuizQuestionResponse,
)
from app.common.enums import QuizDifficulty, QuizStatus, OrgUserRole
from app.agents.quiz_agent.services.quiz_access_service import QuizAccessService
from app.agents.quiz_agent.services.quiz_generator_service import QuizGeneratorService
from app.shared.services.pricing_service import (
    calculate_quiz_credits,
    MCQ_SESSION_GROUNDING_CREDITS,
    MCQ_DOCUMENT_GROUNDING_CREDITS,
)

logger = logging.getLogger(__name__)


class QuizCrudService:
    """
    Manages CRUD lifecycle and options for MCQ quizzes.
    """

    @staticmethod
    async def get_quiz_options(
        db: Optional[AsyncSession] = None,
        project_id: Optional[UUID] = None,
        user_id: Optional[UUID] = None,
    ) -> QuizOptionsResponse:
        """
        Returns available options, difficulties, bounds, and statuses for MCQ quizzes.
        """
        if db is not None and project_id is not None and user_id is not None:
            await QuizAccessService.verify_project_access(db, project_id, user_id)

        return QuizOptionsResponse(
            difficulties=[d.value for d in QuizDifficulty],
            min_questions=10,
            max_questions=200,
            statuses=[s.value for s in QuizStatus],
        )

    @staticmethod
    async def create_quiz(
        db: AsyncSession,
        project_id: UUID,
        user_id: UUID,
        payload: CreateQuizRequest,
        background_tasks: BackgroundTasks,
    ) -> QuizSummaryResponse:
        """
        Validates input, checks security boundaries, initializes a ProjectQuiz record,
        and schedules asynchronous question generation in the background.
        """
        # 1. Verify project ownership
        project = await QuizAccessService.verify_project_access(db, project_id, user_id)

        # 1.5. Per-user concurrent quiz generation cap (prevents semaphore exhaustion)
        MAX_CONCURRENT_GENERATING = 2
        from sqlalchemy import func as sa_func
        generating_count_result = await db.execute(
            select(sa_func.count(ProjectQuiz.id)).filter(
                ProjectQuiz.user_id == user_id,
                ProjectQuiz.status == QuizStatus.GENERATING,
            )
        )
        generating_count = generating_count_result.scalar() or 0
        if generating_count >= MAX_CONCURRENT_GENERATING:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"You already have {generating_count} quiz(es) generating. Please wait for them to finish before creating another.",
            )

        # 2. Validate question boundaries
        if payload.max_questions < 10 or payload.max_questions > 200:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="max_questions must be an integer between 10 and 200",
            )

        # 3. Verify session ownership if session_id is provided
        if payload.session_id:
            await QuizAccessService.verify_session_access(
                db=db,
                session_id=payload.session_id,
                project_id=project_id,
                user_id=user_id,
            )

        # 4. Verify document ownership if document_ids are provided (max 1 document allowed)
        if payload.document_ids:
            if len(payload.document_ids) > 1:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Only 1 document can be attached for quiz generation.",
                )
            await QuizAccessService.verify_documents_access(
                db=db,
                document_ids=payload.document_ids,
                project_id=project_id,
            )

        # 4.5. Check and deduct credits for quiz generation
        has_session = bool(payload.session_id)
        has_document = bool(payload.document_ids and len(payload.document_ids) > 0)
        required_credits = calculate_quiz_credits(
            question_count=payload.max_questions,
            has_session=has_session,
            has_document=has_document,
        )

        user_stmt = select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
        user_res = await db.execute(user_stmt)
        user = user_res.scalars().first()
        if not user:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

        if user.role != OrgUserRole.SUPER_ADMIN and user.credits < required_credits:
            extra_msg = []
            if has_session:
                extra_msg.append(f"+{MCQ_SESSION_GROUNDING_CREDITS} session")
            if has_document:
                extra_msg.append(f"+{MCQ_DOCUMENT_GROUNDING_CREDITS} PDF")
            breakdown_str = f" ({payload.max_questions} MCQs{' ' + ' '.join(extra_msg) if extra_msg else ''})"
            raise HTTPException(
                status_code=status.HTTP_402_PAYMENT_REQUIRED,
                detail=f"Insufficient credits. Generating this quiz requires {required_credits} credits{breakdown_str}, but your balance is {user.credits} credits. Please top up your balance.",
            )

        if user.credits >= required_credits:
            user.credits -= required_credits

        # 5. Create Quiz Record in GENERATING state
        curriculum_val = payload.curriculum or project.curriculum or "Standard Academic"
        language_val = payload.language or (project.language.value if hasattr(project.language, "value") else str(project.language))
        grade_val = payload.grade_level or project.grade_level or "General"

        quiz = ProjectQuiz(
            project_id=project.id,
            user_id=user_id,
            title=payload.name.strip(),
            prompt=payload.prompt.strip(),
            difficulty=payload.difficulty,
            curriculum=curriculum_val,
            language=language_val,
            grade_level=grade_val,
            max_questions=payload.max_questions,
            status=QuizStatus.GENERATING,
            context_session_id=payload.session_id,
        )
        db.add(quiz)
        await db.commit()
        await db.refresh(quiz)

        # 6. Dispatch background task for AI generation
        background_tasks.add_task(
            QuizGeneratorService.generate_quiz_async,
            cast(UUID, quiz.id),
            project_id,
            user_id,
            payload,
        )

        return QuizSummaryResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(Optional[UUID], quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=0,
            status=cast(QuizStatus, quiz.status),
            is_completed=bool(quiz.is_completed),
            has_completed_once=bool(getattr(quiz, 'has_completed_once', False) or quiz.is_completed),
            score=cast(Optional[int], quiz.score),
            percentage=cast(Optional[float], quiz.percentage),
            context_session_id=cast(Optional[UUID], quiz.context_session_id),
            error_message=cast(Optional[str], quiz.error_message),
            created_at=cast(datetime, quiz.created_at),
            updated_at=cast(datetime, quiz.updated_at),
        )

    @staticmethod
    async def list_project_quizzes(
        db: AsyncSession,
        project_id: UUID,
        user_id: UUID,
    ) -> List[QuizSummaryResponse]:
        """
        Lists all MCQ quizzes for a given project.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)

        stmt = (
            select(ProjectQuiz)
            .options(selectinload(ProjectQuiz.questions))
            .filter(
                ProjectQuiz.user_id == user_id,
                (ProjectQuiz.project_id == project_id) | (ProjectQuiz.project_id.is_(None)),
            )
            .order_by(ProjectQuiz.created_at.desc())
        )
        result = await db.execute(stmt)
        quizzes = result.scalars().all()

        summaries: List[QuizSummaryResponse] = []
        for q in quizzes:
            q_questions = cast(List[QuizQuestion], q.questions or [])
            summaries.append(
                QuizSummaryResponse(
                    id=cast(UUID, q.id),
                    project_id=cast(Optional[UUID], q.project_id),
                    title=str(q.title),
                    prompt=str(q.prompt),
                    difficulty=cast(QuizDifficulty, q.difficulty),
                    curriculum=cast(Optional[str], q.curriculum),
                    language=cast(Optional[str], q.language),
                    grade_level=cast(Optional[str], q.grade_level),
                    max_questions=cast(int, q.max_questions),
                    total_questions=len(q_questions),
                    status=cast(QuizStatus, q.status),
                    is_completed=bool(q.is_completed),
                    has_completed_once=bool(getattr(q, 'has_completed_once', False) or q.is_completed),
                    score=cast(Optional[int], q.score),
                    percentage=cast(Optional[float], q.percentage),
                    context_session_id=cast(Optional[UUID], q.context_session_id),
                    error_message=cast(Optional[str], q.error_message),
                    created_at=cast(datetime, q.created_at),
                    updated_at=cast(datetime, q.updated_at),
                )
            )
        return summaries

    @staticmethod
    async def get_quiz_details(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
    ) -> QuizResponse:
        """
        Retrieves full details of a specific quiz including question answer keys and explanations.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)

        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=True)
        questions_list = cast(List[QuizQuestion], quiz.questions or [])
        sorted_questions = sorted(questions_list, key=lambda q: cast(int, q.question_order))

        return QuizResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(Optional[UUID], quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=len(sorted_questions),
            estimated_total_seconds=quiz.estimated_total_seconds,
            status=cast(QuizStatus, quiz.status),
            is_completed=bool(quiz.is_completed),
            has_completed_once=bool(getattr(quiz, 'has_completed_once', False) or quiz.is_completed),
            score=cast(Optional[int], quiz.score),
            percentage=cast(Optional[float], quiz.percentage),
            context_session_id=cast(Optional[UUID], quiz.context_session_id),
            error_message=cast(Optional[str], quiz.error_message),
            questions=[QuizQuestionResponse.model_validate(q) for q in sorted_questions],
            created_at=cast(datetime, quiz.created_at),
            updated_at=cast(datetime, quiz.updated_at),
        )

    @staticmethod
    async def delete_quiz(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
    ) -> Dict[str, Any]:
        """
        Deletes a quiz and all associated questions and student performance records.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)
        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=False)

        if quiz.status in (QuizStatus.GENERATING, QuizStatus.PENDING):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot delete a quiz while it is being generated.",
            )

        await db.delete(quiz)
        await db.commit()
        return {"success": True, "message": f"Quiz {quiz_id} successfully deleted"}

    @staticmethod
    async def retry_quiz(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
        background_tasks: BackgroundTasks,
    ) -> QuizSummaryResponse:
        """
        Retries generating questions for a quiz (e.g. if it failed or timed out during generation).
        Clears previous error, removes any partial questions, resets status to GENERATING,
        and launches the background generation task.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)
        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=False)

        # Remove any existing partial questions
        del_stmt = delete(QuizQuestion).filter(QuizQuestion.quiz_id == quiz.id)
        await db.execute(del_stmt)

        # Reset quiz state to GENERATING
        quiz.status = QuizStatus.GENERATING
        quiz.error_message = None
        await db.commit()
        await db.refresh(quiz)

        # Reconstruct payload from saved quiz parameters
        payload = CreateQuizRequest(
            name=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            session_id=cast(Optional[UUID], quiz.context_session_id),
            document_ids=[],
        )

        background_tasks.add_task(
            QuizGeneratorService.generate_quiz_async,
            cast(UUID, quiz.id),
            project_id,
            user_id,
            payload,
        )

        return QuizSummaryResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(Optional[UUID], quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=0,
            status=cast(QuizStatus, quiz.status),
            is_completed=bool(quiz.is_completed),
            has_completed_once=bool(getattr(quiz, 'has_completed_once', False) or quiz.is_completed),
            score=cast(Optional[int], quiz.score),
            percentage=cast(Optional[float], quiz.percentage),
            context_session_id=cast(Optional[UUID], quiz.context_session_id),
            error_message=None,
            created_at=cast(datetime, quiz.created_at),
            updated_at=cast(datetime, quiz.updated_at),
        )

    @staticmethod
    async def continue_quiz(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
        background_tasks: BackgroundTasks,
    ) -> QuizSummaryResponse:
        """
        Continues generating questions if a quiz has fewer questions than requested (e.g. 143 < 150).
        Retains all existing questions and appends the missing questions in the background.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)
        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=True)

        existing_count = len(quiz.questions) if quiz.questions else 0
        target_count = quiz.max_questions or 10

        if existing_count >= target_count or quiz.status == QuizStatus.GENERATING:
            return QuizSummaryResponse(
                id=cast(UUID, quiz.id),
                project_id=cast(Optional[UUID], quiz.project_id),
                title=str(quiz.title),
                prompt=str(quiz.prompt),
                difficulty=cast(QuizDifficulty, quiz.difficulty),
                curriculum=cast(Optional[str], quiz.curriculum),
                language=cast(Optional[str], quiz.language),
                grade_level=cast(Optional[str], quiz.grade_level),
                max_questions=cast(int, quiz.max_questions),
                total_questions=existing_count,
                status=cast(QuizStatus, quiz.status),
                is_completed=bool(quiz.is_completed),
                has_completed_once=bool(getattr(quiz, 'has_completed_once', False) or quiz.is_completed),
                score=cast(Optional[int], quiz.score),
                percentage=cast(Optional[float], quiz.percentage),
                context_session_id=cast(Optional[UUID], quiz.context_session_id),
                error_message=quiz.error_message,
                created_at=cast(datetime, quiz.created_at),
                updated_at=cast(datetime, quiz.updated_at),
            )

        deficit = target_count - existing_count

        # Mark quiz state to GENERATING
        quiz.status = QuizStatus.GENERATING
        quiz.error_message = None
        await db.commit()
        await db.refresh(quiz)

        background_tasks.add_task(
            QuizGeneratorService.continue_quiz_generation_async,
            cast(UUID, quiz.id),
            project_id,
            user_id,
            deficit,
        )

        return QuizSummaryResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(Optional[UUID], quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=existing_count,
            status=cast(QuizStatus, quiz.status),
            is_completed=bool(quiz.is_completed),
            has_completed_once=bool(getattr(quiz, 'has_completed_once', False) or quiz.is_completed),
            score=cast(Optional[int], quiz.score),
            percentage=cast(Optional[float], quiz.percentage),
            context_session_id=cast(Optional[UUID], quiz.context_session_id),
            error_message=None,
            created_at=cast(datetime, quiz.created_at or datetime.now(timezone.utc)),
            updated_at=cast(datetime, quiz.updated_at or datetime.now(timezone.utc)),
        )
