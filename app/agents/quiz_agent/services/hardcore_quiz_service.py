import logging
import random
from typing import List, Dict, Any, Optional, cast
from uuid import UUID
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import (
    QuizStudentQuestionResponse,
    QuestionGradingResult,
)
from app.schemas.hardcore_quiz_schema import (
    HardcoreQuizLaunchRequest,
    HardcoreQuizSessionResponse,
    HardcoreQuizSubmitRequest,
    HardcoreQuizResultResponse,
)
from app.common.enums import QuizStatus
from app.agents.quiz_agent.services.quiz_access_service import QuizAccessService

logger = logging.getLogger(__name__)


class HardcoreQuizService:
    """
    Core engine for the Hardcore MCQ Challenge mode:
    - Verifies 3+ quiz unlock requirements
    - Assembles session-filtered, weakness-prioritized, deduplicated pools capped at 30 questions
    - Evaluates student performance and auto-skips on question timeouts
    """

    @staticmethod
    async def get_hardcore_quiz_pool(
        db: AsyncSession,
        project_id: UUID,
        user_id: UUID,
        payload: HardcoreQuizLaunchRequest,
    ) -> HardcoreQuizSessionResponse:
        """
        Assembles a randomized, deduplicated 30-question pool for the Hardcore Quiz Challenge mode:
        1. Enforces minimum 3 ready quizzes in the project to unlock.
        2. Filters by session_ids or quiz_ids if specified.
        3. Deduplicates identical questions across quizzes by normalized text.
        4. Prioritizes questions covering student's historical mistakes & weak topics.
        5. Shuffles and caps pool to min(30, payload.max_questions, available).
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)

        # 1. Fetch all ready quizzes in project
        all_quizzes_stmt = (
            select(ProjectQuiz)
            .filter(
                ProjectQuiz.user_id == user_id,
                (ProjectQuiz.project_id == project_id) | (ProjectQuiz.project_id.is_(None)),
                ProjectQuiz.status == QuizStatus.READY,
            )
        )
        all_quizzes_res = await db.execute(all_quizzes_stmt)
        all_ready_quizzes = all_quizzes_res.scalars().all()
        quizzes_count = len(all_ready_quizzes)

        if quizzes_count < 3:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Hardcore mode requires at least 3 ready MCQ quizzes to unlock (currently {quizzes_count}/3)."
            )

        # 2. Filter quizzes based on quiz_ids or session_ids if specified
        target_quizzes = all_ready_quizzes
        if payload.quiz_ids and len(payload.quiz_ids) > 0:
            target_quiz_set = {qid for qid in payload.quiz_ids}
            matched_quizzes = [
                q for q in all_ready_quizzes
                if q.id in target_quiz_set
            ]
            if matched_quizzes:
                target_quizzes = matched_quizzes
        elif payload.session_ids and len(payload.session_ids) > 0:
            target_session_set = {sid for sid in payload.session_ids}
            matched_quizzes = [
                q for q in all_ready_quizzes
                if q.context_session_id in target_session_set
            ]
            if matched_quizzes:
                target_quizzes = matched_quizzes

        target_quiz_ids = [q.id for q in target_quizzes]

        # 3. Load all questions for target quizzes
        questions_stmt = (
            select(QuizQuestion)
            .filter(QuizQuestion.quiz_id.in_(target_quiz_ids))
        )
        questions_res = await db.execute(questions_stmt)
        all_questions = list(questions_res.scalars().all())

        if not all_questions:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No questions found across the selected quizzes to construct a Hardcore challenge."
            )

        # Deduplicate questions by normalized question text so students never receive duplicate questions
        seen_question_texts: set[str] = set()
        deduped_questions: List[QuizQuestion] = []
        for q in all_questions:
            normalized_text = " ".join((q.question_text or "").strip().lower().split())
            if normalized_text and normalized_text not in seen_question_texts:
                seen_question_texts.add(normalized_text)
                deduped_questions.append(q)
            elif not normalized_text and q.id not in [dq.id for dq in deduped_questions]:
                deduped_questions.append(q)

        # 4. Identify student past mistakes to prioritize weakness resolution
        past_mistakes_qids: set = set()
        for qz in target_quizzes:
            if qz.saved_answers and isinstance(qz.saved_answers, dict):
                for qid_k, chosen_v in qz.saved_answers.items():
                    matching_q = next((q for q in deduped_questions if str(q.id) == str(qid_k)), None)
                    if matching_q and matching_q.correct_option_id and chosen_v != matching_q.correct_option_id:
                        past_mistakes_qids.add(matching_q.id)

        # Split questions into weakness-prioritized vs general
        weakness_questions = [q for q in deduped_questions if q.id in past_mistakes_qids]
        general_questions = [q for q in deduped_questions if q.id not in past_mistakes_qids]

        random.shuffle(weakness_questions)
        random.shuffle(general_questions)

        prioritized_pool = weakness_questions + general_questions
        # Cap pool to maximum 30 questions
        max_q = min(30, max(1, payload.max_questions or 30))
        selected_questions = prioritized_pool[:max_q]
        # Shuffle final selection so weakness questions are smoothly integrated throughout the run
        random.shuffle(selected_questions)

        # Format student questions with re-indexed question_order (1 to N)
        student_questions: List[QuizStudentQuestionResponse] = []
        for idx, q in enumerate(selected_questions, start=1):
            student_questions.append(
                QuizStudentQuestionResponse(
                    id=cast(UUID, q.id),
                    quiz_id=cast(UUID, q.quiz_id),
                    question_order=idx,
                    question_text=str(q.question_text),
                    options=cast(List[Dict[str, Any]], q.options),
                    difficulty=cast(Optional[str], q.difficulty),
                    topic=cast(Optional[str], q.topic),
                    estimated_seconds=getattr(q, "estimated_seconds", 60) or 60,
                )
            )

        covered_quizzes: List[UUID] = [cast(UUID, q.id) for q in target_quizzes]
        covered_sessions: List[UUID] = list({
            cast(UUID, q.context_session_id)
            for q in target_quizzes
            if q.context_session_id is not None
        })

        return HardcoreQuizSessionResponse(
            questions=student_questions,
            total_available_questions=len(deduped_questions),
            covered_quiz_ids=covered_quizzes,
            covered_session_ids=covered_sessions,
            is_unlocked=True,
            required_quizzes_count=3,
            current_quizzes_count=quizzes_count,
        )

    @staticmethod
    async def grade_hardcore_quiz(
        db: AsyncSession,
        project_id: UUID,
        user_id: UUID,
        submission: HardcoreQuizSubmitRequest,
    ) -> HardcoreQuizResultResponse:
        """
        Grades a submitted Hardcore quiz challenge without mutating existing quiz records.
        """
        await QuizAccessService.verify_project_access(db, project_id, user_id)

        user_answers = submission.answers or {}
        timed_out_set = set(submission.timed_out_question_ids or [])
        unanswered_set = set(getattr(submission, "unanswered_question_ids", []) or [])

        question_ids_str = list(user_answers.keys()) + list(timed_out_set) + list(unanswered_set)
        if not question_ids_str:
            return HardcoreQuizResultResponse(
                score=0,
                total_questions=0,
                percentage=0.0,
                seconds_elapsed=submission.seconds_elapsed or 0,
                timed_out_count=0,
                results=[],
            )

        # Convert to UUIDs safely
        valid_uuids: List[UUID] = []
        for qid in set(question_ids_str):
            try:
                valid_uuids.append(UUID(str(qid)))
            except (ValueError, TypeError):
                continue

        if not valid_uuids:
            return HardcoreQuizResultResponse(
                score=0,
                total_questions=0,
                percentage=0.0,
                seconds_elapsed=submission.seconds_elapsed or 0,
                timed_out_count=0,
                results=[],
            )

        questions_stmt = (
            select(QuizQuestion)
            .join(ProjectQuiz, QuizQuestion.quiz_id == ProjectQuiz.id)
            .filter(
                QuizQuestion.id.in_(valid_uuids),
                ProjectQuiz.project_id == project_id,
                ProjectQuiz.user_id == user_id,
            )
        )
        questions_res = await db.execute(questions_stmt)
        questions_map = {str(q.id): q for q in questions_res.scalars().all()}

        correct_count = 0
        timed_out_count = 0
        results: List[QuestionGradingResult] = []

        for idx, (qid_str, q) in enumerate(questions_map.items(), start=1):
            is_timeout = qid_str in timed_out_set
            selected_opt = user_answers.get(qid_str)

            if is_timeout:
                timed_out_count += 1
                selected_opt = None

            if selected_opt:
                selected_opt = selected_opt.strip().upper()

            expected_opt = q.correct_option_id.strip().upper() if q.correct_option_id else ""
            is_correct = bool(selected_opt and selected_opt == expected_opt and not is_timeout)

            if is_correct:
                correct_count += 1

            results.append(
                QuestionGradingResult(
                    question_id=cast(UUID, q.id),
                    question_order=idx,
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

        # Wire learner model: update Bayesian Knowledge Tracing (BKT) and spaced repetition
        try:
            from app.shared.services.mastery_engine_service import mastery_engine_service
            for res_item in results:
                concept_name = res_item.topic or "Hardcore Challenge"
                concept = await mastery_engine_service.get_or_create_concept(
                    db,
                    name=concept_name,
                    subject="general",
                    difficulty=0.8
                )
                await mastery_engine_service.record_attempt(
                    db,
                    user_id=user_id,
                    concept_id=concept.id,
                    is_correct=res_item.is_correct
                )
        except Exception as m_err:
            logger.warning(f"[HardcoreQuizService] Failed to record learner mastery attempts: {m_err}")

        total_q = len(results)
        percentage = round((correct_count / total_q) * 100, 1) if total_q > 0 else 0.0

        return HardcoreQuizResultResponse(
            score=correct_count,
            total_questions=total_q,
            percentage=percentage,
            seconds_elapsed=submission.seconds_elapsed or 0,
            timed_out_count=timed_out_count,
            results=results,
        )
