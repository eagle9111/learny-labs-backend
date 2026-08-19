import json
import logging
import math
import uuid
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.session_transcript import SessionTranscript
from app.models.session_memory import SessionMemory
from app.models.session_lesson_plan import SessionLessonPlan
from app.models.project_document import ProjectDocument
from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import CreateQuizRequest
from app.common.enums import QuizDifficulty, QuizStatus
from app.core.llm_client import get_llm_client
from app.core.config import get_settings
from app.shared.tools.document_tool import _extract_single_doc
from app.shared.services.llm_resilience_service import llm_resilience_service
from google.genai import types

logger = logging.getLogger(__name__)


class LLMQuizOption(BaseModel):
    id: str = Field(..., description="Option identifier: 'A', 'B', 'C', or 'D'")
    text: str = Field(..., description="Option explanation text")


class LLMQuizQuestion(BaseModel):
    question: str = Field(..., description="The multiple choice question stem")
    options: List[LLMQuizOption] = Field(..., min_length=4, max_length=4, description="Exactly 4 distinct options (A, B, C, D)")
    correct_option_id: str = Field(..., description="The correct option ID, must be one of 'A', 'B', 'C', or 'D'")
    explanation: str = Field(..., description="Detailed pedagogical explanation of why this answer is correct and others are incorrect")
    difficulty: str = Field(..., description="Question difficulty: 'easy', 'medium', 'hard', or 'hardcore'")
    topic: str = Field(..., description="Specific subtopic or concept tested")


class LLMQuizBatch(BaseModel):
    questions: List[LLMQuizQuestion] = Field(..., description="List of generated MCQ questions")


class QuizGeneratorService:
    @staticmethod
    async def extract_study_context(
        db: AsyncSession,
        project: Project,
        session_id: Optional[uuid.UUID],
        document_ids: Optional[List[uuid.UUID]],
    ) -> str:
        """
        Extracts grounding context from project metadata, session transcripts/memory,
        and attached documents.
        """
        context_parts: List[str] = []

        # 1. Project Level Context
        context_parts.append(f"PROJECT OVERVIEW:\n- Subject: {project.subject or project.name}\n- Curriculum: {project.curriculum or 'Standard'}\n- Grade Level: {project.grade_level or 'Not specified'}\n- Language: {project.language.value if hasattr(project.language, 'value') else project.language}\n- Prior Knowledge: {project.prior_knowledge.value if hasattr(project.prior_knowledge, 'value') else project.prior_knowledge}")

        # 2. Session Context (if provided)
        if session_id:
            session_stmt = (
                select(SessionModel)
                .filter(SessionModel.id == session_id, SessionModel.project_id == project.id)
            )
            session_res = await db.execute(session_stmt)
            session = session_res.scalars().first()

            if session:
                context_parts.append(f"\nGROUNDING SESSION: '{session.name}'")
                if session.learning_goal:
                    context_parts.append(f"- Learning Goal: {session.learning_goal}")

                # Fetch lesson plan
                plan_stmt = select(SessionLessonPlan).filter(SessionLessonPlan.session_id == session.id)
                plan_res = await db.execute(plan_stmt)
                plan = plan_res.scalars().first()
                if plan and plan.plan_json:
                    context_parts.append(f"- Lesson Plan:\n{plan.plan_json}")

                # Fetch key memory topics
                mem_stmt = select(SessionMemory).filter(SessionMemory.session_id == session.id)
                mem_res = await db.execute(mem_stmt)
                memory = mem_res.scalars().first()
                if memory:
                    if memory.topics_mastered:
                        context_parts.append(f"- Mastered Topics: {memory.topics_mastered}")
                    if memory.topics_pending:
                        context_parts.append(f"- Pending Topics: {memory.topics_pending}")
                    if memory.detected_misconceptions:
                        context_parts.append(f"- Areas of Confusion: {memory.detected_misconceptions}")

                # Fetch recent transcripts
                transcripts_stmt = (
                    select(SessionTranscript)
                    .filter(SessionTranscript.session_id == session.id)
                    .order_by(SessionTranscript.created_at.asc())
                    .limit(50)
                )
                transcripts_res = await db.execute(transcripts_stmt)
                transcripts = transcripts_res.scalars().all()
                if transcripts:
                    dialogue_lines = [f"{t.sender.upper()}: {t.text[:300]}" for t in transcripts]
                    context_parts.append("- Session Dialogue Summary:\n" + "\n".join(dialogue_lines[-20:]))

        # 3. Document Context (if provided)
        if document_ids:
            docs_stmt = (
                select(ProjectDocument)
                .filter(ProjectDocument.id.in_(document_ids), ProjectDocument.project_id == project.id)
            )
            docs_res = await db.execute(docs_stmt)
            docs = docs_res.scalars().all()
            if docs:
                doc_sections: List[str] = []
                for d in docs:
                    try:
                        extracted, _ = await _extract_single_doc(d, query="", start_page=1, end_page=20)
                        if extracted and extracted.strip():
                            doc_sections.append(f"--- SOURCE DOCUMENT: {d.filename} ---\n{extracted.strip()}")
                        else:
                            doc_sections.append(f"--- SOURCE DOCUMENT: {d.filename} ---")
                    except Exception as doc_err:
                        logger.warning(f"[QuizGeneratorService] Could not extract text for {d.filename}: {doc_err}")
                        doc_sections.append(f"--- SOURCE DOCUMENT: {d.filename} ---")

                if doc_sections:
                    context_parts.append("\nATTACHED SOURCE MATERIALS & DOCUMENTS:\n" + "\n\n".join(doc_sections))

        return "\n\n".join(context_parts)

    @classmethod
    async def _generate_batch(
        cls,
        client: Any,
        model_name: str,
        system_instruction: str,
        batch_prompt: str,
    ) -> List[LLMQuizQuestion]:
        """
        Executes a single structured generation call with Google GenAI SDK.
        """
        config = types.GenerateContentConfig(
            system_instruction=system_instruction,
            response_mime_type="application/json",
            response_schema=LLMQuizBatch,
            temperature=0.7,
        )

        response = await llm_resilience_service.generate_content_safe(
            client=client,
            model=model_name,
            contents=batch_prompt,
            config=config,
        )

        if not response or not response.text:
            logger.warning("[QuizGeneratorService] Empty response received from LLM")
            return []

        try:
            data = json.loads(response.text)
            batch = LLMQuizBatch.model_validate(data)
            return batch.questions
        except Exception as e:
            logger.error(f"[QuizGeneratorService] Error parsing LLM quiz batch: {e}. Raw text: {response.text[:300]}")
            return []

    @classmethod
    async def generate_quiz(
        cls,
        db: AsyncSession,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: CreateQuizRequest,
    ) -> ProjectQuiz:
        """
        Coordinates full MCQ Quiz generation:
        1. Verifies project ownership.
        2. Extracts contextual study materials.
        3. Generates 10 to 200 MCQ questions in managed batches.
        4. Persists the quiz and question records to the database.
        """
        # Fetch project
        project_stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
        project_res = await db.execute(project_stmt)
        project = project_res.scalars().first()
        if not project:
            raise ValueError(f"Project {project_id} not found or access denied")

        # Clamp max_questions strictly within 10 to 200
        target_questions = max(10, min(200, payload.max_questions))

        # Build context
        context_str = await cls.extract_study_context(
            db=db,
            project=project,
            session_id=payload.session_id,
            document_ids=payload.document_ids,
        )

        # Difficulty & Curriculum Settings
        diff_val = payload.difficulty.value if hasattr(payload.difficulty, "value") else str(payload.difficulty)
        curriculum_val = payload.curriculum or project.curriculum or "Standard Academic"
        language_val = payload.language or (project.language.value if hasattr(project.language, "value") else str(project.language))
        grade_val = payload.grade_level or project.grade_level or "General"

        # Create Quiz Record in PENDING state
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

        # Prepare Batching Strategy
        BATCH_SIZE = 15  # Optimal batch size for rich questions and reliable JSON generation
        num_batches = math.ceil(target_questions / BATCH_SIZE)

        system_instruction = (
            "You are an elite academic assessment designer and tutor. Your task is to generate "
            "rigorous, formative, and educational multiple-choice questions (MCQs) strictly grounded in "
            "the provided student study context and user focus prompt.\n\n"
            "STRICT GROUNDING & QUESTION RULES:\n"
            "1. When source documents, transcripts, or session memory are provided in the study context, "
            "EVERY question stem, correct option, and distractor MUST be strictly substantiated by and derived "
            "from that source material. Do NOT hallucinate concepts not present in the reference documents.\n"
            "2. Each question must have EXACTLY 4 distinct, plausible options labeled 'A', 'B', 'C', and 'D'.\n"
            "3. There must be exactly ONE unambiguously correct option.\n"
            "4. Distractors (wrong options) must reflect common conceptual misconceptions, not silly or absurd choices.\n"
            "5. Provide a thorough, pedagogical explanation explaining why the correct choice is right and clarifying misconceptions "
            "with direct reference to the study materials.\n"
            f"6. All questions must match Difficulty: {diff_val.upper()}, Curriculum: {curriculum_val}, Grade Level: {grade_val}, Language: {language_val}.\n"
            "7. Ensure no question is repeated or trivially rephrased across batches."
        )

        client = get_llm_client()
        settings = get_settings()
        model_name = getattr(settings, "GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash"

        generated_questions: List[LLMQuizQuestion] = []

        try:
            quiz.status = QuizStatus.GENERATING
            await db.commit()

            for batch_idx in range(num_batches):
                questions_in_this_batch = min(BATCH_SIZE, target_questions - len(generated_questions))
                if questions_in_this_batch <= 0:
                    break

                batch_focus_notes = ""
                if num_batches > 1:
                    batch_focus_notes = (
                        f"\nBATCH {batch_idx + 1}/{num_batches}: Generate {questions_in_this_batch} unique questions. "
                        f"Focus on distinct aspect/subtopic group #{batch_idx + 1} of the focus area. "
                        "Avoid duplicate concepts from other questions."
                    )

                batch_prompt = (
                    f"STUDY CONTEXT:\n{context_str}\n\n"
                    f"USER FOCUS PROMPT / TOPIC: '{payload.prompt}'\n"
                    f"DIFFICULTY LEVEL: {diff_val.upper()}\n"
                    f"LANGUAGE: {language_val}\n"
                    f"REQUIRED QUESTIONS IN THIS BATCH: {questions_in_this_batch}\n"
                    f"{batch_focus_notes}\n\n"
                    f"Generate {questions_in_this_batch} high-quality MCQ questions adhering to the schema."
                )

                batch_result = await cls._generate_batch(
                    client=client,
                    model_name=model_name,
                    system_instruction=system_instruction,
                    batch_prompt=batch_prompt,
                )

                if batch_result:
                    generated_questions.extend(batch_result)
                else:
                    logger.warning(f"[QuizGeneratorService] Batch {batch_idx + 1} produced no questions.")

            # If no questions could be produced at all, fail gracefully with an informative error
            if not generated_questions:
                raise ValueError("The AI generator was unable to extract valid questions from the provided prompt and context. Please verify your prompt or source documents and try again.")

            # Persist questions into database
            question_models: List[QuizQuestion] = []
            for order, q in enumerate(generated_questions[:target_questions], start=1):
                # Ensure options format is valid list of dicts
                clean_options = [
                    {"id": opt.id.strip().upper(), "text": opt.text.strip()}
                    for opt in q.options
                ]
                clean_correct_id = q.correct_option_id.strip().upper()
                if clean_correct_id not in ["A", "B", "C", "D"] and clean_options:
                    clean_correct_id = clean_options[0]["id"]

                q_model = QuizQuestion(
                    quiz_id=quiz.id,
                    question_order=order,
                    question_text=q.question.strip(),
                    options=clean_options,
                    correct_option_id=clean_correct_id,
                    explanation=q.explanation.strip(),
                    difficulty=q.difficulty or diff_val,
                    topic=q.topic or payload.prompt,
                )
                question_models.append(q_model)

            db.add_all(question_models)
            quiz.status = QuizStatus.READY
            await db.commit()

            # Refresh and load questions eagerly
            reloaded_stmt = (
                select(ProjectQuiz)
                .options(selectinload(ProjectQuiz.questions))
                .filter(ProjectQuiz.id == quiz.id)
            )
            reloaded_res = await db.execute(reloaded_stmt)
            loaded_quiz = reloaded_res.scalars().first()
            return loaded_quiz or quiz

        except Exception as e:
            logger.error(f"[QuizGeneratorService] Quiz generation failed: {e}", exc_info=True)
            quiz.status = QuizStatus.FAILED
            quiz.error_message = str(e)
            await db.commit()
            raise e

    @classmethod
    async def generate_quiz_async(
        cls,
        quiz_id: uuid.UUID,
        project_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: CreateQuizRequest,
    ) -> None:
        """
        Background task worker for asynchronous quiz generation.
        Opens an isolated AsyncSession to prevent holding long-lived transactions.
        """
        from app.db.connection import SessionLocal
        async with SessionLocal() as db:
            try:
                # 1. Fetch quiz record
                quiz_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id)
                quiz_res = await db.execute(quiz_stmt)
                quiz = quiz_res.scalars().first()
                if not quiz:
                    logger.error(f"[QuizGeneratorService] Quiz {quiz_id} not found for background generation")
                    return

                # 2. Fetch project
                project_stmt = select(Project).filter(Project.id == project_id, Project.user_id == user_id)
                project_res = await db.execute(project_stmt)
                project = project_res.scalars().first()
                if not project:
                    quiz.status = QuizStatus.FAILED
                    quiz.error_message = "Project not found or access denied"
                    await db.commit()
                    return

                target_questions = max(10, min(200, payload.max_questions))

                # 3. Build grounding context
                context_str = await cls.extract_study_context(
                    db=db,
                    project=project,
                    session_id=payload.session_id,
                    document_ids=payload.document_ids,
                )

                diff_val = payload.difficulty.value if hasattr(payload.difficulty, "value") else str(payload.difficulty)
                curriculum_val = payload.curriculum or project.curriculum or "Standard Academic"
                language_val = payload.language or (project.language.value if hasattr(project.language, "value") else str(project.language))
                grade_val = payload.grade_level or project.grade_level or "General"

                BATCH_SIZE = 15
                num_batches = math.ceil(target_questions / BATCH_SIZE)

                system_instruction = (
                    "You are an elite academic assessment designer and tutor. Your task is to generate "
                    "rigorous, formative, and educational multiple-choice questions (MCQs) strictly grounded in "
                    "the provided student study context and user focus prompt.\n\n"
                    "STRICT GROUNDING & QUESTION RULES:\n"
                    "1. When source documents, transcripts, or session memory are provided in the study context, "
                    "EVERY question stem, correct option, and distractor MUST be strictly substantiated by and derived "
                    "from that source material. Do NOT hallucinate concepts not present in the reference documents.\n"
                    "2. Each question must have EXACTLY 4 distinct, plausible options labeled 'A', 'B', 'C', and 'D'.\n"
                    "3. There must be exactly ONE unambiguously correct option.\n"
                    "4. Distractors (wrong options) must reflect common conceptual misconceptions, not silly or absurd choices.\n"
                    "5. Provide a thorough, pedagogical explanation explaining why the correct choice is right and clarifying misconceptions "
                    "with direct reference to the study materials.\n"
                    f"6. All questions must match Difficulty: {diff_val.upper()}, Curriculum: {curriculum_val}, Grade Level: {grade_val}, Language: {language_val}.\n"
                    "7. Ensure no question is repeated or trivially rephrased across batches."
                )

                client = get_llm_client()
                settings = get_settings()
                model_name = getattr(settings, "GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash"

                generated_questions: List[LLMQuizQuestion] = []
                quiz.status = QuizStatus.GENERATING
                await db.commit()

                for batch_idx in range(num_batches):
                    questions_in_this_batch = min(BATCH_SIZE, target_questions - len(generated_questions))
                    if questions_in_this_batch <= 0:
                        break

                    batch_focus_notes = ""
                    if num_batches > 1:
                        batch_focus_notes = (
                            f"\nBATCH {batch_idx + 1}/{num_batches}: Generate {questions_in_this_batch} unique questions. "
                            f"Focus on distinct aspect/subtopic group #{batch_idx + 1} of the focus area. "
                            "Avoid duplicate concepts from other questions."
                        )

                    batch_prompt = (
                        f"STUDY CONTEXT:\n{context_str}\n\n"
                        f"USER FOCUS PROMPT / TOPIC: '{payload.prompt}'\n"
                        f"DIFFICULTY LEVEL: {diff_val.upper()}\n"
                        f"LANGUAGE: {language_val}\n"
                        f"REQUIRED QUESTIONS IN THIS BATCH: {questions_in_this_batch}\n"
                        f"{batch_focus_notes}\n\n"
                        f"Generate {questions_in_this_batch} high-quality MCQ questions adhering to the schema."
                    )

                    batch_result = await cls._generate_batch(
                        client=client,
                        model_name=model_name,
                        system_instruction=system_instruction,
                        batch_prompt=batch_prompt,
                    )

                    if batch_result:
                        generated_questions.extend(batch_result)
                    else:
                        logger.warning(f"[QuizGeneratorService] Background Batch {batch_idx + 1} produced no questions.")

                if not generated_questions:
                    quiz.status = QuizStatus.FAILED
                    quiz.error_message = "The AI generator was unable to extract valid questions from the provided prompt and context."
                    await db.commit()
                    return

                question_models: List[QuizQuestion] = []
                for order, q in enumerate(generated_questions[:target_questions], start=1):
                    clean_options = [
                        {"id": opt.id.strip().upper(), "text": opt.text.strip()}
                        for opt in q.options
                    ]
                    clean_correct_id = q.correct_option_id.strip().upper()
                    if clean_correct_id not in ["A", "B", "C", "D"] and clean_options:
                        clean_correct_id = clean_options[0]["id"]

                    q_model = QuizQuestion(
                        quiz_id=quiz.id,
                        question_order=order,
                        question_text=q.question.strip(),
                        options=clean_options,
                        correct_option_id=clean_correct_id,
                        explanation=q.explanation.strip(),
                        difficulty=q.difficulty or diff_val,
                        topic=q.topic or payload.prompt,
                    )
                    question_models.append(q_model)

                db.add_all(question_models)
                quiz.status = QuizStatus.READY
                await db.commit()
                logger.info(f"[QuizGeneratorService] Successfully generated {len(question_models)} questions for quiz {quiz_id}")

            except Exception as e:
                logger.error(f"[QuizGeneratorService] Background generation failed for quiz {quiz_id}: {e}", exc_info=True)
                try:
                    quiz_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id)
                    quiz_res = await db.execute(quiz_stmt)
                    quiz = quiz_res.scalars().first()
                    if quiz:
                        quiz.status = QuizStatus.FAILED
                        quiz.error_message = str(e)
                        await db.commit()
                except Exception as inner_err:
                    logger.error(f"[QuizGeneratorService] Error saving failed status: {inner_err}")

