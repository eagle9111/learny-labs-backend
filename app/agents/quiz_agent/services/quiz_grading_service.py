import logging
from typing import List, Dict, Any, Optional, cast
from uuid import UUID
from datetime import datetime
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import (
    QuizTakeResponse,
    QuizStudentQuestionResponse,
    SaveQuizProgressRequest,
    QuizSubmitRequest,
    QuestionGradingResult,
    QuizSubmissionResultResponse,
)
from app.common.enums import QuizDifficulty, QuizStatus
from app.agents.quiz_agent.services.quiz_access_service import QuizAccessService

logger = logging.getLogger(__name__)


class QuizGradingService:
    """
    Handles student test-taking delivery, progress autosaving, and answer submission grading.
    """

    @staticmethod
    async def get_quiz_for_taking(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
    ) -> QuizTakeResponse:
        """
        Anti-cheat student-facing test retrieval.
        Strictly omits correct_option_id and explanation from questions so students cannot inspect network payload to cheat.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)
        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=True)

        questions_list = cast(List[QuizQuestion], quiz.questions or [])
        sorted_questions = sorted(questions_list, key=lambda q: cast(int, q.question_order))

        student_questions: List[QuizStudentQuestionResponse] = []
        for q in sorted_questions:
            student_questions.append(
                QuizStudentQuestionResponse(
                    id=cast(UUID, q.id),
                    quiz_id=cast(UUID, q.quiz_id),
                    question_order=cast(int, q.question_order),
                    question_text=str(q.question_text),
                    options=cast(List[Dict[str, Any]], q.options),
                    difficulty=cast(Optional[str], q.difficulty),
                    topic=cast(Optional[str], q.topic),
                    estimated_seconds=getattr(q, "estimated_seconds", 60) or 60,
                )
            )
        # If quiz is marked completed and has saved answers, restore the graded submission results
        submission_result: Optional[QuizSubmissionResultResponse] = None
        if quiz.is_completed and isinstance(quiz.saved_answers, dict) and quiz.saved_answers:
            user_answers = cast(Dict[str, str], quiz.saved_answers)
            correct_count = 0
            grading_results: List[QuestionGradingResult] = []

            for q in sorted_questions:
                q_id_str = str(q.id)
                selected_opt = user_answers.get(q_id_str)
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
                        topic=getattr(q, "topic", None),
                        estimated_seconds=getattr(q, "estimated_seconds", 60) or 60,
                    )
                )

            total_q = len(sorted_questions)
            pct = round((correct_count / total_q) * 100, 1) if total_q > 0 else 0.0
            submission_result = QuizSubmissionResultResponse(
                quiz_id=cast(UUID, quiz.id),
                score=quiz.score if quiz.score is not None else correct_count,
                total_questions=total_q,
                percentage=quiz.percentage if quiz.percentage is not None else pct,
                results=grading_results,
            )

        return QuizTakeResponse(
            id=cast(UUID, quiz.id),
            project_id=cast(Optional[UUID], quiz.project_id),
            title=str(quiz.title),
            prompt=str(quiz.prompt),
            difficulty=cast(QuizDifficulty, quiz.difficulty),
            curriculum=cast(Optional[str], quiz.curriculum),
            language=cast(Optional[str], quiz.language),
            grade_level=cast(Optional[str], quiz.grade_level),
            max_questions=cast(int, quiz.max_questions),
            total_questions=len(student_questions),
            estimated_total_seconds=quiz.estimated_total_seconds,
            status=cast(QuizStatus, quiz.status),
            is_completed=bool(quiz.is_completed),
            has_completed_once=bool(getattr(quiz, 'has_completed_once', False) or quiz.is_completed),
            score=quiz.score,
            percentage=quiz.percentage,
            saved_answers=cast(Dict[str, str], quiz.saved_answers) if isinstance(quiz.saved_answers, dict) else {},
            seconds_elapsed=cast(int, quiz.seconds_elapsed or 0),
            questions=student_questions,
            submission_result=submission_result,
            created_at=cast(Optional[datetime], quiz.created_at),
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
        Persists student in-progress selected answers and elapsed timer to the database.
        Supports reset_completion for retaking quizzes while preserving has_completed_once.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)
        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=False)

        if getattr(payload, 'reset_completion', False):
            quiz.is_completed = False  # type: ignore[assignment]
            quiz.score = None  # type: ignore[assignment]
            quiz.percentage = None  # type: ignore[assignment]
            quiz.saved_answers = {}  # type: ignore[assignment]
            quiz.seconds_elapsed = 0  # type: ignore[assignment]
        else:
            if payload.answers is not None:
                quiz.saved_answers = payload.answers  # type: ignore[assignment]
            if payload.seconds_elapsed is not None:
                quiz.seconds_elapsed = payload.seconds_elapsed  # type: ignore[assignment]

        await db.commit()
        return {"success": True, "saved_answers": quiz.saved_answers, "seconds_elapsed": quiz.seconds_elapsed}

    @staticmethod
    async def submit_quiz_answers(
        db: AsyncSession,
        project_id: UUID,
        quiz_id: UUID,
        user_id: UUID,
        submission: QuizSubmitRequest,
    ) -> QuizSubmissionResultResponse:
        """
        Grades submitted answers securely against stored questions in the database,
        computes score, and returns detailed results and explanations.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)
        quiz = await QuizAccessService.get_user_quiz(db, quiz_id, user_id, with_questions=True)

        questions_list = cast(List[QuizQuestion], quiz.questions or [])
        if not questions_list:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Quiz has no questions to grade",
            )

        sorted_questions = sorted(questions_list, key=lambda q: cast(int, q.question_order))
        user_answers = submission.answers or {}

        correct_count = 0
        grading_results: List[QuestionGradingResult] = []

        for q in sorted_questions:
            q_id_str = str(q.id)
            selected_opt = user_answers.get(q_id_str)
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
                    topic=getattr(q, "topic", None),
                    estimated_seconds=getattr(q, "estimated_seconds", 60) or 60,
                )
            )

        total_q = len(sorted_questions)
        percentage = round((correct_count / total_q) * 100, 1) if total_q > 0 else 0.0

        # Update saved answers, completion status, ever completed flag and score in database
        quiz.saved_answers = user_answers  # type: ignore[assignment]
        quiz.is_completed = True  # type: ignore[assignment]
        quiz.has_completed_once = True  # type: ignore[assignment]
        quiz.score = correct_count  # type: ignore[assignment]
        if submission.seconds_elapsed is not None and submission.seconds_elapsed > 0:
            quiz.seconds_elapsed = submission.seconds_elapsed  # type: ignore[assignment]
        await db.commit()

        # Wire learner model: update Bayesian Knowledge Tracing (BKT) and spaced repetition
        try:
            from app.shared.services.mastery_engine_service import mastery_engine_service
            subject_str = getattr(quiz, "subject", "General") or "General"
            for g_res in grading_results:
                concept_name = g_res.topic or subject_str
                concept = await mastery_engine_service.get_or_create_concept(
                    db,
                    name=concept_name,
                    subject=str(subject_str),
                    difficulty=0.5
                )
                await mastery_engine_service.record_attempt(
                    db,
                    user_id=user_id,
                    concept_id=concept.id,
                    is_correct=g_res.is_correct
                )
        except Exception as m_err:
            logger.warning(f"[QuizGradingService] Failed to record learner mastery attempts: {m_err}")

        return QuizSubmissionResultResponse(
            quiz_id=cast(UUID, quiz.id),
            score=correct_count,
            total_questions=total_q,
            percentage=percentage,
            results=grading_results,
        )
