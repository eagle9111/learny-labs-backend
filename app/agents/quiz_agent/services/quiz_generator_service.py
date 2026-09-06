import asyncio
import logging
import math
import uuid
from typing import List, Optional, Any, cast
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.project import Project
from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import CreateQuizRequest
from app.common.enums import QuizStatus
from app.core.config import get_settings

# Domain schemas
from app.agents.quiz_agent.schemas import (
    LLMQuizOption,
    LLMQuizQuestion,
    LLMQuizBatch,
    LLMQuizResponse,
)

# Subordinate modular services
from app.agents.quiz_agent.services.quiz_context_service import QuizContextService
from app.agents.quiz_agent.services.quiz_prompt_builder import QuizPromptBuilder
from app.agents.quiz_agent.services.quiz_deduplicator import QuizDeduplicator

logger = logging.getLogger(__name__)

# Global concurrency control across all concurrent quiz requests
_global_quiz_semaphore: Optional[asyncio.Semaphore] = None
_fast_lane_semaphore: Optional[asyncio.Semaphore] = None


def get_global_quiz_semaphore() -> asyncio.Semaphore:
    """
    Returns the server-wide semaphore that regulates bulk concurrent LLM batch calls
    to prevent provider rate limiting across heavy concurrent users.
    """
    global _global_quiz_semaphore
    if _global_quiz_semaphore is None:
        limit = max(10, getattr(get_settings(), "MAX_CONCURRENT_QUIZ_BATCHES", 100))
        _global_quiz_semaphore = asyncio.Semaphore(limit)
    return _global_quiz_semaphore


def get_fast_lane_semaphore() -> asyncio.Semaphore:
    """
    Dedicated high-throughput semaphore for small (10-25 questions) quizzes
    ensuring standard small quizzes NEVER wait behind 150-question bulk jobs.
    """
    global _fast_lane_semaphore
    if _fast_lane_semaphore is None:
        _fast_lane_semaphore = asyncio.Semaphore(500)
    return _fast_lane_semaphore


class QuizGeneratorService:
    """
    Coordinates MCQ quiz generation:
    - Extracts context via QuizContextService
    - Formulates prompts via QuizPromptBuilder
    - Calls LLM in parallel batches gated by server concurrency semaphore
    - Deduplicates question stems via QuizDeduplicator
    - Persists results without holding database connections during LLM calls
    """

    # ----------------------------------------------------------------------
    # Backward Compatibility Delegations
    # ----------------------------------------------------------------------
    @staticmethod
    def _normalize_question_stem(text: str) -> str:
        return QuizDeduplicator.normalize_question_stem(text)

    @classmethod
    def _is_duplicate_question(
        cls,
        candidate: LLMQuizQuestion,
        existing_questions: List[LLMQuizQuestion],
    ) -> bool:
        return QuizDeduplicator.is_duplicate_question(candidate, existing_questions)

    @classmethod
    def _build_system_instruction(
        cls,
        language_val: str,
        diff_val: str,
        curriculum_val: str,
        grade_val: str,
    ) -> str:
        return QuizPromptBuilder.build_system_instruction(
            language_val=language_val,
            diff_val=diff_val,
            curriculum_val=curriculum_val,
            grade_val=grade_val,
        )

    @classmethod
    async def extract_study_context(
        cls,
        db: AsyncSession,
        project: Project,
        session_id: Optional[uuid.UUID],
        document_ids: Optional[List[uuid.UUID]],
    ) -> str:
        return await QuizContextService.extract_study_context(
            db=db,
            project=project,
            session_id=session_id,
            document_ids=document_ids,
        )

    # ----------------------------------------------------------------------
    # Batch Generation and LLM Execution
    # ----------------------------------------------------------------------
    @classmethod
    async def _generate_batch(
        cls,
        system_instruction: str,
        batch_prompt: str,
    ) -> List[LLMQuizQuestion]:
        """
        Executes a single structured generation call with unified LLM service (DeepSeek with Gemini fallback).
        """
        from app.core.llm import llm_service

        try:
            data = await llm_service.generate_json_from_prompt(
                prompt=batch_prompt,
                system_instruction=system_instruction,
                temperature=0.7,
            )
            if isinstance(data, dict):
                if "questions" in data:
                    batch = LLMQuizBatch.model_validate(data)
                    return batch.questions
                elif "items" in data:
                    batch = LLMQuizBatch.model_validate({"questions": data["items"]})
                    return batch.questions
            elif isinstance(data, list):
                batch = LLMQuizBatch.model_validate({"questions": data})
                return batch.questions
            return []
        except Exception as e:
            logger.error(f"[QuizGeneratorService] Error generating/parsing LLM quiz batch: {e}")
            return []

    @classmethod
    def _build_quiz_question_models(
        cls,
        quiz_id: uuid.UUID,
        questions: List[LLMQuizQuestion],
        diff_val: str,
        topic_prompt: str,
    ) -> List[QuizQuestion]:
        """
        Maps validated LLMQuizQuestion models into SQLAlchemy QuizQuestion entity rows.
        """
        question_models: List[QuizQuestion] = []
        for order, q in enumerate(questions, start=1):
            clean_options = [
                {
                    "id": str(getattr(opt, "id", None) or (opt.get("id", "A") if isinstance(opt, dict) else "A")).strip().upper(),
                    "text": str(getattr(opt, "text", None) or (opt.get("text", "") if isinstance(opt, dict) else "")).strip(),
                }
                for opt in q.options
            ]
            clean_correct_id = q.correct_option_id.strip().upper()
            if clean_correct_id not in ["A", "B", "C", "D"] and clean_options:
                clean_correct_id = clean_options[0]["id"]

            est_sec = getattr(q, "estimated_seconds", 60) or 60
            est_sec = max(15, min(300, int(est_sec)))

            q_text = (q.question_text or q.question or "").strip()
            q_model = QuizQuestion(
                quiz_id=quiz_id,
                question_order=order,
                question_text=q_text,
                options=clean_options,
                correct_option_id=clean_correct_id,
                explanation=q.explanation.strip(),
                difficulty=q.difficulty or diff_val,
                topic=q.topic or topic_prompt,
                estimated_seconds=est_sec,
            )
            question_models.append(q_model)
        return question_models

    @classmethod
    async def _generate_all_questions(
        cls,
        target_questions: int,
        payload: CreateQuizRequest,
        language_val: str,
        diff_val: str,
        grade_val: str,
        curriculum_val: str,
        context_str: str,
    ) -> List[LLMQuizQuestion]:
        """
        Generates questions in concurrent batches with server-wide semaphore limits,
        Jaccard stem deduplication, and automatic top-up batches on shortfall.
        """
        system_instruction = QuizPromptBuilder.build_system_instruction(
            language_val=language_val,
            diff_val=diff_val,
            curriculum_val=curriculum_val,
            grade_val=grade_val,
        )

        # ======================================================================
        # FAST LANE (<= 25 questions): Direct Priority Execution
        # Runs via dedicated fast lane semaphore without waiting on heavy bulk jobs.
        # Single batch, takes ~3-5 seconds flat!
        # ======================================================================
        if target_questions <= 25:
            fast_semaphore = get_fast_lane_semaphore()
            # Buffer initial fast-lane generation by ~25-30% (e.g. 10 -> 13) so deduplication or LLM undergeneration never leaves a shortfall
            buffered_target = min(35, max(target_questions + 3, math.ceil(target_questions * 1.25)))
            batch_prompt = QuizPromptBuilder.build_batch_prompt(
                prompt=payload.prompt,
                language_val=language_val,
                diff_val=diff_val,
                grade_val=grade_val,
                curriculum_val=curriculum_val,
                count=buffered_target,
                batch_idx=0,
                num_batches=1,
                context_str=context_str,
            )
            async with fast_semaphore:
                raw_questions = await cls._generate_batch(
                    system_instruction=system_instruction,
                    batch_prompt=batch_prompt,
                )

            generated_questions: List[LLMQuizQuestion] = []
            for candidate in raw_questions:
                if len(generated_questions) >= target_questions:
                    break
                if not QuizDeduplicator.is_duplicate_question(candidate, generated_questions):
                    generated_questions.append(candidate)

            # Fast top-up if any deficit remained
            extra_questions: List[LLMQuizQuestion] = []
            if len(generated_questions) < target_questions:
                deficit = target_questions - len(generated_questions)
                recent_stems = [
                    (q.question_text or q.question or "").strip()
                    for q in generated_questions
                    if (q.question_text or q.question)
                ]
                buffered_topup = max(5, math.ceil(deficit * 1.5))
                top_up_prompt = QuizPromptBuilder.build_topup_prompt(
                    prompt=payload.prompt,
                    language_val=language_val,
                    diff_val=diff_val,
                    grade_val=grade_val,
                    curriculum_val=curriculum_val,
                    deficit=buffered_topup,
                    context_str=context_str,
                    recent_stems=recent_stems,
                )
                async with fast_semaphore:
                    extra_questions = await cls._generate_batch(
                        system_instruction=system_instruction,
                        batch_prompt=top_up_prompt,
                    )
                for candidate in extra_questions:
                    if len(generated_questions) >= target_questions:
                        break
                    if not QuizDeduplicator.is_duplicate_question(candidate, generated_questions):
                        generated_questions.append(candidate)

            # Safety fallback: if strict deduplication still left us short, accept non-identical candidate
            if len(generated_questions) < target_questions:
                all_pool = raw_questions + extra_questions
                for candidate in all_pool:
                    if len(generated_questions) >= target_questions:
                        break
                    cand_stem = QuizDeduplicator.normalize_question_stem(candidate.question_text or candidate.question or "")
                    if not cand_stem:
                        continue
                    if not any(QuizDeduplicator.normalize_question_stem(g.question_text or g.question or "") == cand_stem for g in generated_questions):
                        generated_questions.append(candidate)

            if not generated_questions:
                raise ValueError(
                    "The AI generator was unable to extract valid questions from the provided prompt and context. Please verify your prompt or source documents and try again."
                )
            return generated_questions[:target_questions]

        # ======================================================================
        # BULK LANE (> 25 questions): Partitioned Concurrent Batches
        # Partitions 30-item batches across the high-throughput bulk semaphore.
        # ======================================================================
        BATCH_SIZE = 30
        num_batches = math.ceil(target_questions / BATCH_SIZE)
        total_buffered = math.ceil(target_questions * 1.20)
        base_size = total_buffered // num_batches
        remainder = total_buffered % num_batches
        batch_sizes = [base_size + (1 if i < remainder else 0) for i in range(num_batches)]

        bulk_semaphore = get_global_quiz_semaphore()

        async def generate_single_batch(batch_idx: int, count: int) -> List[LLMQuizQuestion]:
            async with bulk_semaphore:
                batch_prompt = QuizPromptBuilder.build_batch_prompt(
                    prompt=payload.prompt,
                    language_val=language_val,
                    diff_val=diff_val,
                    grade_val=grade_val,
                    curriculum_val=curriculum_val,
                    count=count,
                    batch_idx=batch_idx,
                    num_batches=num_batches,
                    context_str=context_str,
                )
                return await cls._generate_batch(
                    system_instruction=system_instruction,
                    batch_prompt=batch_prompt,
                )

        tasks = [generate_single_batch(i, count) for i, count in enumerate(batch_sizes)]
        batch_results = await asyncio.gather(*tasks, return_exceptions=True)

        generated_questions: List[LLMQuizQuestion] = []
        for res in batch_results:
            if isinstance(res, list):
                for candidate in res:
                    if len(generated_questions) >= target_questions:
                        break
                    if not QuizDeduplicator.is_duplicate_question(candidate, generated_questions):
                        generated_questions.append(candidate)
            elif isinstance(res, Exception):
                logger.warning(f"[QuizGeneratorService] Concurrent batch generation error: {res}")

        # Supplemental top-up if any deficit remained
        if len(generated_questions) < target_questions:
            deficit = target_questions - len(generated_questions)
            logger.info(f"[QuizGeneratorService] Shortfall of {deficit} questions. Executing fast top-up batch...")
            recent_stems = [
                (q.question_text or q.question or "").strip()
                for q in generated_questions
                if (q.question_text or q.question)
            ]
            buffered_topup_count = max(5, math.ceil(deficit * 1.4))
            top_up_prompt = QuizPromptBuilder.build_topup_prompt(
                prompt=payload.prompt,
                language_val=language_val,
                diff_val=diff_val,
                grade_val=grade_val,
                curriculum_val=curriculum_val,
                deficit=buffered_topup_count,
                context_str=context_str,
                recent_stems=recent_stems,
            )
            async with bulk_semaphore:
                extra = await cls._generate_batch(
                    system_instruction=system_instruction,
                    batch_prompt=top_up_prompt,
                )
            for candidate in extra:
                if len(generated_questions) >= target_questions:
                    break
                if not QuizDeduplicator.is_duplicate_question(candidate, generated_questions):
                    generated_questions.append(candidate)

        if not generated_questions:
            raise ValueError(
                "The AI generator was unable to extract valid questions from the provided prompt and context. Please verify your prompt or source documents and try again."
            )

        return generated_questions[:target_questions]

    # ----------------------------------------------------------------------
    # Synchronous Orchestration (Same DB session)
    # ----------------------------------------------------------------------
    @classmethod
    async def generate_quiz_questions(
        cls,
        db: AsyncSession,
        quiz_id: uuid.UUID,
        user_id: uuid.UUID,
        project_id: uuid.UUID,
        payload: CreateQuizRequest,
    ) -> ProjectQuiz:
        """
        Coordinates AI MCQ question generation for an existing ProjectQuiz:
        1. Loads the quiz and project from the database.
        2. Extracts contextual study materials & student profile weaknesses.
        3. Generates 10 to 200 MCQ questions with concurrent batching.
        4. Persists the question records and marks the quiz as READY.
        """
        quiz_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id, ProjectQuiz.user_id == user_id)
        quiz_res = await db.execute(quiz_stmt)
        quiz = quiz_res.scalars().first()
        if not quiz:
            raise ValueError(f"Quiz {quiz_id} not found or access denied")

        project_stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
        project_res = await db.execute(project_stmt)
        project = project_res.scalars().first()
        if not project:
            raise ValueError(f"Project {project_id} not found or access denied")

        raw_max = payload.max_questions or getattr(quiz, "max_questions", 10) or 10
        target_questions: int = max(10, min(200, int(raw_max)))

        # Build context
        context_str = await cls.extract_study_context(
            db=db,
            project=project,
            session_id=payload.session_id,
            document_ids=payload.document_ids,
        )

        diff_val = payload.difficulty.value if hasattr(payload.difficulty, "value") else str(payload.difficulty or quiz.difficulty)
        curriculum_val = payload.curriculum or project.curriculum or "Standard Academic"
        language_val = payload.language or (project.language.value if hasattr(project.language, "value") else str(project.language))
        grade_val = payload.grade_level or project.grade_level or "General"

        try:
            quiz.status = QuizStatus.GENERATING
            await db.commit()

            generated_questions = await cls._generate_all_questions(
                target_questions=target_questions,
                payload=payload,
                language_val=language_val,
                diff_val=diff_val,
                grade_val=grade_val,
                curriculum_val=curriculum_val,
                context_str=context_str,
            )

            question_models = cls._build_quiz_question_models(
                quiz_id=quiz.id,
                questions=generated_questions,
                diff_val=diff_val,
                topic_prompt=payload.prompt,
            )

            db.add_all(question_models)
            quiz.questions = question_models
            quiz.status = QuizStatus.READY
            quiz.error_message = None
            await db.commit()

            return quiz

        except Exception as e:
            logger.error(f"[QuizGeneratorService] Quiz generation failed for quiz {quiz_id}: {e}", exc_info=True)
            try:
                await db.rollback()
                failed_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id)
                failed_res = await db.execute(failed_stmt)
                failed_quiz = failed_res.scalars().first()
                if failed_quiz:
                    failed_quiz.status = QuizStatus.FAILED
                    failed_quiz.error_message = str(e)[:500]
                    await db.commit()
            except Exception as rollback_err:
                logger.error(f"[QuizGeneratorService] Failed to set quiz failure status: {rollback_err}")
            raise e

    @classmethod
    async def generate_quiz(
        cls,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: CreateQuizRequest,
    ) -> ProjectQuiz:
        """
        Coordinates full MCQ Quiz generation synchronously:
        1. Verifies project ownership and creates ProjectQuiz record in PENDING state.
        2. Generates questions and persists them to the database.
        """
        project_stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
        project_res = await db.execute(project_stmt)
        project = project_res.scalars().first()
        if not project:
            raise ValueError(f"Project {project_id} not found or access denied")

        target_questions = max(10, min(200, payload.max_questions))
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
            max_questions=target_questions,
            status=QuizStatus.PENDING,
            context_session_id=payload.session_id,
        )
        db.add(quiz)
        await db.commit()
        await db.refresh(quiz)

        return await cls.generate_quiz_questions(
            db=db,
            quiz_id=cast(uuid.UUID, quiz.id),
            user_id=user_id,
            project_id=project_id,
            payload=payload,
        )

    # ----------------------------------------------------------------------
    # Asynchronous Worker (Decoupled DB Read & Write)
    # ----------------------------------------------------------------------
    @classmethod
    async def generate_quiz_async(
        cls,
        quiz_id: uuid.UUID,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: CreateQuizRequest,
        session_factory: Any = None,
    ) -> None:
        """
        Background task worker for asynchronous quiz generation.
        Separates DB read and write phases from the LLM batch loop so that
        the database connection is NOT held open while waiting for DeepSeek/Gemini.
        """
        if session_factory is None:
            from app.db.connection import SessionLocal
            session_factory = SessionLocal

        # -------------------------------------------------------------
        # Phase 1: Fast DB read (Extract context & mark GENERATING)
        # -------------------------------------------------------------
        try:
            async with session_factory() as db:
                quiz_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id, ProjectQuiz.user_id == user_id)
                quiz_res = await db.execute(quiz_stmt)
                quiz = quiz_res.scalars().first()
                if not quiz:
                    logger.error(f"[QuizGeneratorService] Quiz {quiz_id} not found or access denied")
                    return

                project_stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
                project_res = await db.execute(project_stmt)
                project = project_res.scalars().first()
                if not project:
                    logger.error(f"[QuizGeneratorService] Project {project_id} not found or access denied")
                    return

                raw_max = payload.max_questions or getattr(quiz, "max_questions", 10) or 10
                target_questions: int = max(10, min(200, int(raw_max)))

                context_str = await cls.extract_study_context(
                    db=db,
                    project=project,
                    session_id=payload.session_id,
                    document_ids=payload.document_ids,
                )

                diff_val = payload.difficulty.value if hasattr(payload.difficulty, "value") else str(payload.difficulty or quiz.difficulty)
                curriculum_val = payload.curriculum or project.curriculum or "Standard Academic"
                language_val = payload.language or (project.language.value if hasattr(project.language, "value") else str(project.language))
                grade_val = payload.grade_level or project.grade_level or "General"

                quiz.status = QuizStatus.GENERATING
                await db.commit()
        except Exception as e:
            logger.error(f"[QuizGeneratorService] Failed to initialize quiz {quiz_id}: {e}", exc_info=True)
            return

        # -------------------------------------------------------------
        # Phase 2: Concurrent LLM Generation (NO database connection held!)
        # -------------------------------------------------------------
        try:
            generated_questions = await cls._generate_all_questions(
                target_questions=target_questions,
                payload=payload,
                language_val=language_val,
                diff_val=diff_val,
                grade_val=grade_val,
                curriculum_val=curriculum_val,
                context_str=context_str,
            )

            # -------------------------------------------------------------
            # Phase 3: Fast DB write (Persist questions & mark READY)
            # -------------------------------------------------------------
            async with session_factory() as db:
                quiz_stmt = select(ProjectQuiz).options(selectinload(ProjectQuiz.questions)).filter(ProjectQuiz.id == quiz_id)
                quiz_res = await db.execute(quiz_stmt)
                quiz = quiz_res.scalars().first()
                if not quiz:
                    return

                question_models = cls._build_quiz_question_models(
                    quiz_id=quiz.id,
                    questions=generated_questions,
                    diff_val=diff_val,
                    topic_prompt=payload.prompt,
                )

                db.add_all(question_models)
                quiz.status = QuizStatus.READY
                quiz.error_message = None
                await db.commit()

        except Exception as e:
            logger.error(f"[QuizGeneratorService] Background generation failed for quiz {quiz_id}: {e}", exc_info=True)
            try:
                async with session_factory() as db:
                    failed_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id)
                    failed_res = await db.execute(failed_stmt)
                    failed_quiz = failed_res.scalars().first()
                    if failed_quiz:
                        failed_quiz.status = QuizStatus.FAILED
                        failed_quiz.error_message = str(e)[:500]
                        await db.commit()
            except Exception as rollback_err:
                logger.error(f"[QuizGeneratorService] Failed to set quiz failure status: {rollback_err}")

    @classmethod
    async def continue_quiz_generation_async(
        cls,
        quiz_id: uuid.UUID,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        deficit: int,
        session_factory: Any = None,
    ) -> None:
        """
        Background task worker to continue generating missing questions for a quiz
        when existing question count < max_questions.
        Appends newly generated questions to the existing quiz without touching previous questions.
        """
        if session_factory is None:
            from app.db.connection import SessionLocal
            session_factory = SessionLocal

        # Phase 1: Fast DB read (~15ms)
        try:
            async with session_factory() as db:
                quiz_stmt = select(ProjectQuiz).options(selectinload(ProjectQuiz.questions)).filter(
                    ProjectQuiz.id == quiz_id, ProjectQuiz.user_id == user_id
                )
                quiz_res = await db.execute(quiz_stmt)
                quiz = quiz_res.scalars().first()
                if not quiz:
                    logger.error(f"[QuizGeneratorService] Quiz {quiz_id} not found")
                    return

                project_stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
                project_res = await db.execute(project_stmt)
                project = project_res.scalars().first()
                if not project:
                    logger.error(f"[QuizGeneratorService] Project {project_id} not found")
                    return

                existing_questions_data = [
                    {
                        "question_text": (q.question_text or "").strip(),
                        "options": [
                            {
                                "id": str(getattr(opt, "id", None) or (opt.get("id", "A") if isinstance(opt, dict) else "A")).strip().upper(),
                                "text": str(getattr(opt, "text", None) or (opt.get("text", "") if isinstance(opt, dict) else "")).strip(),
                            }
                            for opt in (q.options if isinstance(q.options, list) else [])
                        ],
                        "correct_option_id": q.correct_option_id or "A",
                    }
                    for q in (quiz.questions or [])
                ]
                current_count = len(existing_questions_data)
                actual_deficit = max(1, (quiz.max_questions or 10) - current_count)

                # Collect existing question stems for anti-duplication
                existing_stems = [
                    d["question_text"]
                    for d in existing_questions_data
                    if d["question_text"]
                ]

                context_str = await cls.extract_study_context(
                    db=db,
                    project=project,
                    session_id=quiz.context_session_id,
                    document_ids=None,
                )

                diff_val = quiz.difficulty.value if hasattr(quiz.difficulty, "value") else str(quiz.difficulty)
                curriculum_val = quiz.curriculum or project.curriculum or "Standard Academic"
                language_val = quiz.language or (project.language.value if hasattr(project.language, "value") else str(project.language))
                grade_val = quiz.grade_level or project.grade_level or "General"
                topic_prompt = quiz.prompt

                system_instruction = QuizPromptBuilder.build_system_instruction(
                    language_val=language_val,
                    diff_val=diff_val,
                    curriculum_val=curriculum_val,
                    grade_val=grade_val,
                )
        except Exception as e:
            logger.error(f"[QuizGeneratorService] Failed to initialize continue generation for quiz {quiz_id}: {e}", exc_info=True)
            return

        # Phase 2: LLM Generation (0 DB connections held!)
        try:
            logger.info(
                f"[QuizGeneratorService] Continuing quiz {quiz_id}: current_count={current_count}, target={quiz.max_questions}, deficit={actual_deficit}"
            )
            raw_new_questions: List[LLMQuizQuestion] = []
            extra: List[LLMQuizQuestion] = []

            if actual_deficit <= 25:
                # Fast Lane: single batch with generous buffer (minimum 5) so at least actual_deficit questions succeed deduplication
                buffered_deficit = max(actual_deficit + 4, 5)
                top_up_prompt = QuizPromptBuilder.build_topup_prompt(
                    prompt=topic_prompt,
                    language_val=language_val,
                    diff_val=diff_val,
                    grade_val=grade_val,
                    curriculum_val=curriculum_val,
                    deficit=buffered_deficit,
                    context_str=context_str,
                    recent_stems=existing_stems,
                )
                fast_semaphore = get_fast_lane_semaphore()
                async with fast_semaphore:
                    raw_new_questions = await cls._generate_batch(
                        system_instruction=system_instruction,
                        batch_prompt=top_up_prompt,
                    )
            else:
                # Bulk Lane: Partitioned Concurrent Batches (max 30 per batch)
                BATCH_SIZE = 30
                num_batches = math.ceil(actual_deficit / BATCH_SIZE)
                total_buffered = math.ceil(actual_deficit * 1.25)
                base_size = total_buffered // num_batches
                remainder = total_buffered % num_batches
                batch_sizes = [base_size + (1 if i < remainder else 0) for i in range(num_batches)]

                logger.info(
                    f"[QuizGeneratorService] Continuing quiz {quiz_id} with {num_batches} parallel batches: sizes={batch_sizes}"
                )
                bulk_semaphore = get_global_quiz_semaphore()

                sample_stems = "\n".join([f"- {s[:140]}" for s in existing_stems[-30:]]) if existing_stems else "None"
                anti_dup_clause = f"\n\nSTRICT ANTI-DUPLICATION: Do NOT duplicate these existing questions:\n{sample_stems}\n"

                async def generate_continue_batch(batch_idx: int, count: int) -> List[LLMQuizQuestion]:
                    async with bulk_semaphore:
                        batch_prompt = QuizPromptBuilder.build_batch_prompt(
                            prompt=topic_prompt,
                            language_val=language_val,
                            diff_val=diff_val,
                            grade_val=grade_val,
                            curriculum_val=curriculum_val,
                            count=count,
                            batch_idx=batch_idx,
                            num_batches=num_batches,
                            context_str=context_str,
                        ) + anti_dup_clause
                        return await cls._generate_batch(
                            system_instruction=system_instruction,
                            batch_prompt=batch_prompt,
                        )

                tasks = [generate_continue_batch(i, count) for i, count in enumerate(batch_sizes)]
                batch_results = await asyncio.gather(*tasks, return_exceptions=True)

                for res in batch_results:
                    if isinstance(res, list):
                        raw_new_questions.extend(res)
                    elif isinstance(res, Exception):
                        logger.warning(f"[QuizGeneratorService] Continue batch generation error: {res}")

            # Build mock LLMQuizQuestion models for existing questions to run deduplicator
            existing_llm_models = [
                LLMQuizQuestion(
                    question_text=d["question_text"],
                    options=d["options"],
                    correct_option_id=d["correct_option_id"],
                )
                for d in existing_questions_data
            ]

            accepted_questions: List[LLMQuizQuestion] = []
            for candidate in raw_new_questions:
                if len(accepted_questions) >= actual_deficit:
                    break
                if not QuizDeduplicator.is_duplicate_question(candidate, existing_llm_models) and \
                   not QuizDeduplicator.is_duplicate_question(candidate, accepted_questions):
                    accepted_questions.append(candidate)

            # Supplemental top-up if any deficit remains after deduplication
            if len(accepted_questions) < actual_deficit:
                shortfall = actual_deficit - len(accepted_questions)
                logger.info(
                    f"[QuizGeneratorService] Shortfall in continue generation: {shortfall} questions remaining. Running supplemental top-up batch..."
                )
                recent_stems = existing_stems + [
                    (q.question_text or q.question or "").strip()
                    for q in accepted_questions
                    if (q.question_text or q.question)
                ]
                buffered_topup_count = max(shortfall + 4, 5)
                top_up_prompt = QuizPromptBuilder.build_topup_prompt(
                    prompt=topic_prompt,
                    language_val=language_val,
                    diff_val=diff_val,
                    grade_val=grade_val,
                    curriculum_val=curriculum_val,
                    deficit=buffered_topup_count,
                    context_str=context_str,
                    recent_stems=recent_stems,
                )
                topup_sem = get_fast_lane_semaphore() if shortfall <= 25 else get_global_quiz_semaphore()
                try:
                    async with topup_sem:
                        extra = await cls._generate_batch(
                            system_instruction=system_instruction,
                            batch_prompt=top_up_prompt,
                        )
                    for candidate in extra:
                        if len(accepted_questions) >= actual_deficit:
                            break
                        if not QuizDeduplicator.is_duplicate_question(candidate, existing_llm_models) and \
                           not QuizDeduplicator.is_duplicate_question(candidate, accepted_questions):
                            accepted_questions.append(candidate)
                except Exception as topup_err:
                    logger.warning(f"[QuizGeneratorService] Supplemental top-up batch error: {topup_err}")

            # Safety fallback: if strict deduplication still left us short, accept candidates whose stems are not exact matches
            if len(accepted_questions) < actual_deficit:
                all_pool = raw_new_questions + extra
                for candidate in all_pool:
                    if len(accepted_questions) >= actual_deficit:
                        break
                    cand_stem = QuizDeduplicator.normalize_question_stem(candidate.question_text or candidate.question or "")
                    if not cand_stem:
                        continue
                    already_in_existing = any(QuizDeduplicator.normalize_question_stem(d["question_text"]) == cand_stem for d in existing_questions_data)
                    already_in_accepted = any(QuizDeduplicator.normalize_question_stem(a.question_text or a.question or "") == cand_stem for a in accepted_questions)
                    if not already_in_existing and not already_in_accepted:
                        accepted_questions.append(candidate)

            # Phase 3: Fast DB write (~15ms)
            async with session_factory() as db:
                quiz_stmt = select(ProjectQuiz).options(selectinload(ProjectQuiz.questions)).filter(ProjectQuiz.id == quiz_id)
                quiz_res = await db.execute(quiz_stmt)
                quiz = quiz_res.scalars().first()
                if not quiz:
                    return

                new_models: List[QuizQuestion] = []
                start_order = len(quiz.questions) if quiz.questions else 0
                for idx, q in enumerate(accepted_questions, start=start_order + 1):
                    clean_options = [
                        {
                            "id": str(getattr(opt, "id", None) or (opt.get("id", "A") if isinstance(opt, dict) else "A")).strip().upper(),
                            "text": str(getattr(opt, "text", None) or (opt.get("text", "") if isinstance(opt, dict) else "")).strip(),
                        }
                        for opt in q.options
                    ]
                    clean_correct = q.correct_option_id.strip().upper()
                    if clean_correct not in ["A", "B", "C", "D"] and clean_options:
                        clean_correct = clean_options[0]["id"]

                    est_sec = getattr(q, "estimated_seconds", 60) or 60
                    est_sec = max(15, min(300, int(est_sec)))

                    new_models.append(
                        QuizQuestion(
                            quiz_id=quiz.id,
                            question_order=idx,
                            question_text=(q.question_text or q.question or "").strip(),
                            options=clean_options,
                            correct_option_id=clean_correct,
                            explanation=q.explanation.strip(),
                            difficulty=q.difficulty or diff_val,
                            topic=q.topic or topic_prompt,
                            estimated_seconds=est_sec,
                        )
                    )

                if new_models:
                    db.add_all(new_models)
                    quiz.error_message = None
                    logger.info(
                        f"[QuizGeneratorService] Continued quiz {quiz_id}: added {len(new_models)} questions. Total is now {start_order + len(new_models)}/{quiz.max_questions}."
                    )
                else:
                    logger.warning(f"[QuizGeneratorService] Continued quiz {quiz_id}: no new questions could be generated.")
                    quiz.error_message = "No additional unique questions could be generated."

                quiz.status = QuizStatus.READY
                await db.commit()

        except Exception as e:
            logger.error(f"[QuizGeneratorService] Failed to continue quiz {quiz_id}: {e}", exc_info=True)
            try:
                async with session_factory() as db:
                    failed_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id)
                    failed_res = await db.execute(failed_stmt)
                    quiz = failed_res.scalars().first()
                    if quiz:
                        quiz.status = QuizStatus.READY  # Keep ready so existing questions remain playable!
                        quiz.error_message = f"Continue generating interrupted: {str(e)[:200]}"
                        await db.commit()
            except Exception as rollback_err:
                logger.error(f"[QuizGeneratorService] Failed to reset continue status: {rollback_err}")


# Re-export schemas for backward compatibility with existing tests and imports
__all__ = [
    "QuizGeneratorService",
    "LLMQuizOption",
    "LLMQuizQuestion",
    "LLMQuizBatch",
    "LLMQuizResponse",
    "get_global_quiz_semaphore",
]
