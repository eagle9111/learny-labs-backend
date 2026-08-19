import logging
from typing import List, Dict, Any, Optional, cast
from uuid import UUID
from datetime import datetime
from fastapi import BackgroundTasks, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import (
    CreateQuizRequest,
    QuizResponse,
    QuizSummaryResponse,
    QuizOptionsResponse,
    QuizQuestionResponse,
    QuizStudentQuestionResponse,
    QuizTakeResponse,
    SaveQuizProgressRequest,
    QuizSubmitRequest,
    QuestionGradingResult,
    QuizSubmissionResultResponse,
)
from app.common.enums import QuizDifficulty, QuizStatus
from app.agents.quiz_agent.services.quiz_generator_service import QuizGeneratorService

logger = logging.getLogger(__name__)


class QuizService:
    @staticmethod
    async def verify_project_access(db: AsyncSession, project_id: UUID, user_id: UUID) -> Project:
        """
        Verifies project existence and user authorization.
        Raises 404 if project is missing or not owned by the user.
        """
        stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
        result = await db.execute(stmt)
        project = result.scalars().first()
        if not project:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Project not found",
            )
        return project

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
            await QuizService.verify_project_access(db, project_id, user_id)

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
        project = await QuizService.verify_project_access(db, project_id, user_id)

        # 2. Validate question boundaries
        if payload.max_questions < 10 or payload.max_questions > 200:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="max_questions must be an integer between 10 and 200",
            )

        # 3. Verify session ownership if session_id is provided
        if payload.session_id:
            session_stmt = select(SessionModel).filter(
                SessionModel.id == payload.session_id,
                SessionModel.project_id == project.id,
                SessionModel.user_id == user_id,
            )
            session_res = await db.execute(session_stmt)
            session_obj = session_res.scalars().first()
            if not session_obj:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Provided session context does not exist or does not belong to this project",
                )

        # 4. Verify document ownership if document_ids are provided
        if payload.document_ids:
            docs_stmt = select(ProjectDocument).filter(
                ProjectDocument.id.in_(payload.document_ids),
                ProjectDocument.user_id == user_id,
            )
            docs_res = await db.execute(docs_stmt)
            found_docs = docs_res.scalars().all()
            if len(found_docs) != len(payload.document_ids):
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="One or more specified document IDs were not found or access is denied",
                )

        # 5. Extract fallback metadata from project
        curriculum_val = payload.curriculum or project.curriculum or "Standard Academic"
        language_val = payload.language or (
            project.language.value if hasattr(project.language, "value") else str(project.language)
        )
        grade_val = payload.grade_level or project.grade_level or "General"

        # 6. Create initial ProjectQuiz record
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

        # 7. Dispatch background generation worker
        background_tasks.add_task(
            QuizGeneratorService.generate_quiz_async,
            quiz_id=cast(UUID, quiz.id),
            project_id=cast(UUID, project.id),
            user_id=user_id,
            payload=payload,
        )

        return QuizSummaryResponse.model_validate(quiz)

    @staticmethod
    async def list_project_quizzes(
        db: AsyncSession,
        project_id: UUID,
        user_id: UUID,
    ) -> List[QuizSummaryResponse]:
        """
        Lists all MCQ quizzes for a project ordered by creation date descending.
        """
        project = await QuizService.verify_project_access(db, project_id, user_id)

        stmt = (
            select(ProjectQuiz)
            .options(selectinload(ProjectQuiz.questions))
            .filter(ProjectQuiz.project_id == project.id)
            .order_by(ProjectQuiz.created_at.desc())
        )
        res = await db.execute(stmt)
        quizzes = res.scalars().all()

        results: List[QuizSummaryResponse] = []
        for q in quizzes:
            summary = QuizSummaryResponse.model_validate(q)
            if (q.score is not None or q.is_completed) and not summary.is_completed:
                summary.is_completed = True
            results.append(summary)

        return results

    @staticmethod
    async def get_quiz_for_taking(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
    ) -> QuizTakeResponse:
        """
        Retrieves student-facing test payload with strict anti-cheat sanitization:
        omits correct_option_id and explanation from the response.
        """
        project = await QuizService.verify_project_access(db, project_id, user_id)

        stmt = (
            select(ProjectQuiz)
            .options(selectinload(ProjectQuiz.questions))
            .filter(ProjectQuiz.id == quiz_id, ProjectQuiz.project_id == project.id)
        )
        res = await db.execute(stmt)
        quiz = res.scalars().first()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quiz not found",
            )

        if quiz.status != QuizStatus.READY:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Quiz is not ready to take (current status: {quiz.status.value})",
            )

        questions_list = cast(List[QuizQuestion], quiz.questions or [])
        sorted_questions = sorted(questions_list, key=lambda q: cast(int, q.question_order))
        student_questions = [
            QuizStudentQuestionResponse.model_validate(q)
            for q in sorted_questions
        ]

        is_already_completed = bool(quiz.is_completed or (quiz.score is not None))
        submission_result: Optional[QuizSubmissionResultResponse] = None
        if is_already_completed:
            grading_results: List[QuestionGradingResult] = []
            user_answers = quiz.saved_answers or {}
            correct_count = 0
            for q in sorted_questions:
                q_id_str = str(q.id)
                selected_opt = user_answers.get(q_id_str) or user_answers.get(str(q.question_order))
                if selected_opt:
                    selected_opt = selected_opt.strip().upper()
                expected_opt = q.correct_option_id.strip().upper() if q.correct_option_id else ""
                is_corr = bool(selected_opt and selected_opt == expected_opt)
                if is_corr:
                    correct_count += 1
                grading_results.append(
                    QuestionGradingResult(
                        question_id=cast(UUID, q.id),
                        question_order=cast(int, q.question_order),
                        question_text=str(q.question_text),
                        options=cast(List[Dict[str, Any]], q.options),
                        selected_option_id=selected_opt,
                        correct_option_id=str(q.correct_option_id),
                        is_correct=is_corr,
                        explanation=str(q.explanation),
                    )
                )
            total_q = len(sorted_questions)
            pct = round((correct_count / total_q) * 100, 1) if total_q > 0 else 0.0
            submission_result = QuizSubmissionResultResponse(
                quiz_id=cast(UUID, quiz.id),
                score=correct_count,
                total_questions=total_q,
                percentage=pct,
                results=grading_results,
            )

        return QuizTakeResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(UUID, quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=len(student_questions),
            status=cast(QuizStatus, quiz.status),
            is_completed=is_already_completed,
            score=cast(Optional[int], quiz.score),
            percentage=cast(Optional[float], quiz.percentage),
            saved_answers=cast(Dict[str, str], quiz.saved_answers or {}),
            seconds_elapsed=cast(int, quiz.seconds_elapsed or 0),
            questions=student_questions,
            submission_result=submission_result,
        )

    @staticmethod
    async def save_quiz_progress(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
        payload: SaveQuizProgressRequest,
    ) -> Dict[str, Any]:
        """
        Persists student in-progress selected answers and elapsed practice time to the database.
        """
        project = await QuizService.verify_project_access(db, project_id, user_id)

        stmt = select(ProjectQuiz).filter(
            ProjectQuiz.id == quiz_id,
            ProjectQuiz.project_id == project.id,
            ProjectQuiz.user_id == user_id,
        )
        res = await db.execute(stmt)
        quiz = res.scalars().first()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quiz not found",
            )

        quiz.saved_answers = payload.answers  # type: ignore[assignment]
        quiz.seconds_elapsed = payload.seconds_elapsed  # type: ignore[assignment]
        if payload.reset_completion:
            quiz.is_completed = False  # type: ignore[assignment]
            quiz.score = None  # type: ignore[assignment]
            quiz.percentage = None  # type: ignore[assignment]
        await db.commit()

        return {
            "success": True,
            "saved_answers": quiz.saved_answers,
            "seconds_elapsed": quiz.seconds_elapsed,
            "is_completed": quiz.is_completed,
        }

    @staticmethod
    async def submit_quiz_answers(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
        submission: QuizSubmitRequest,
    ) -> QuizSubmissionResultResponse:
        """
        Validates answers against stored questions, computes the score, and returns
        pedagogical results and explanations.
        """
        project = await QuizService.verify_project_access(db, project_id, user_id)

        stmt = (
            select(ProjectQuiz)
            .options(selectinload(ProjectQuiz.questions))
            .filter(ProjectQuiz.id == quiz_id, ProjectQuiz.project_id == project.id)
        )
        res = await db.execute(stmt)
        quiz = res.scalars().first()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quiz not found",
            )

        if quiz.status != QuizStatus.READY:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Cannot submit answers: Quiz is not in ready status (current status: {quiz.status.value})",
            )

        questions_list = cast(List[QuizQuestion], quiz.questions or [])
        sorted_questions = sorted(questions_list, key=lambda q: cast(int, q.question_order))
        if not sorted_questions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="This quiz has no questions to grade",
            )

        user_answers = submission.answers or {}
        correct_count = 0
        grading_results: List[QuestionGradingResult] = []

        for q in sorted_questions:
            q_id_str = str(q.id)
            selected_opt = user_answers.get(q_id_str) or user_answers.get(str(q.question_order))
            if selected_opt:
                selected_opt = selected_opt.strip().upper()

            expected_opt = q.correct_option_id.strip().upper() if q.correct_option_id else ""
            is_correct = bool(selected_opt and selected_opt == expected_opt)
            if is_correct:
                correct_count += 1

            grading_results.append(
                QuestionGradingResult(
                    question_id=cast(UUID, q.id),
                    question_order=cast(int, q.question_order),
                    question_text=str(q.question_text),
                    options=cast(List[Dict[str, Any]], q.options),
                    selected_option_id=selected_opt,
                    correct_option_id=str(q.correct_option_id),
                    is_correct=is_correct,
                    explanation=str(q.explanation),
                )
            )

        total_q = len(sorted_questions)
        percentage = round((correct_count / total_q) * 100, 1) if total_q > 0 else 0.0

        # Update saved answers, completion status and score in database
        quiz.saved_answers = user_answers  # type: ignore[assignment]
        quiz.is_completed = True  # type: ignore[assignment]
        quiz.score = correct_count  # type: ignore[assignment]
        quiz.percentage = percentage  # type: ignore[assignment]
        if submission.seconds_elapsed is not None and submission.seconds_elapsed > 0:
            quiz.seconds_elapsed = submission.seconds_elapsed  # type: ignore[assignment]
        await db.commit()

        return QuizSubmissionResultResponse(
            quiz_id=cast(UUID, quiz.id),
            score=correct_count,
            total_questions=total_q,
            percentage=percentage,
            results=grading_results,
        )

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
        project = await QuizService.verify_project_access(db, project_id, user_id)

        stmt = (
            select(ProjectQuiz)
            .options(selectinload(ProjectQuiz.questions))
            .filter(ProjectQuiz.id == quiz_id, ProjectQuiz.project_id == project.id)
        )
        res = await db.execute(stmt)
        quiz = res.scalars().first()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quiz not found",
            )

        questions_list = cast(List[QuizQuestion], quiz.questions or [])
        sorted_questions = sorted(questions_list, key=lambda q: cast(int, q.question_order))
        return QuizResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(UUID, quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=len(sorted_questions),
            status=cast(QuizStatus, quiz.status),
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
        Deletes a specific quiz and cascades deletion to all associated questions.
        """
        project = await QuizService.verify_project_access(db, project_id, user_id)

        stmt = select(ProjectQuiz).filter(
            ProjectQuiz.id == quiz_id,
            ProjectQuiz.project_id == project.id,
        )
        res = await db.execute(stmt)
        quiz = res.scalars().first()
        if not quiz:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Quiz not found",
            )

        await db.delete(quiz)
        await db.commit()
        return {"success": True, "message": "Quiz deleted successfully"}
