import json
import logging
import math
import uuid
from typing import List, Optional, Dict, Any, cast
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
from app.models.user_learning_profile import UserLearningProfile
from app.schemas.quiz_schema import CreateQuizRequest
from app.common.enums import QuizDifficulty, QuizStatus
from app.core.config import get_settings
from app.shared.tools.document_tool import _extract_single_doc

logger = logging.getLogger(__name__)


from pydantic import BaseModel, Field, model_validator


class LLMQuizOption(BaseModel):
    id: str = Field(..., description="Option identifier: 'A', 'B', 'C', or 'D'")
    text: str = Field(..., description="The option answer text (formatted with LaTeX math '$...$' if mathematical)")


class LLMQuizQuestion(BaseModel):
    question_text: Optional[str] = Field(None, description="The clear question stem (formatted with LaTeX math '$...$' if mathematical)")
    question: Optional[str] = Field(None, description="Alternative field name for question_text")
    options: List[LLMQuizOption] = Field(..., description="Exactly 4 distinct options ('A', 'B', 'C', 'D')")
    correct_option_id: str = Field(..., description="The unambiguously correct option ('A', 'B', 'C', or 'D')")
    explanation: str = Field(default="", description="In-depth pedagogical explanation of the solution, resolving misconceptions with LaTeX math")
    difficulty: Optional[str] = Field(None, description="Question difficulty: 'easy', 'medium', 'hard', or 'hardcore'")
    topic: Optional[str] = Field(None, description="The specific subtopic or curriculum concept tested")
    estimated_seconds: int = Field(
        60,
        description="Realistic time in seconds (20-300) required for a student to solve this question based on difficulty, length, and calculations"
    )

    @model_validator(mode="before")
    @classmethod
    def normalize_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Normalize options if passed as dict {'A': '...', 'B': '...'}
            opts = data.get("options")
            if isinstance(opts, dict):
                data["options"] = [{"id": str(k).strip().upper(), "text": str(v).strip()} for k, v in opts.items()]
            elif isinstance(opts, list):
                norm_opts = []
                for o in opts:
                    if isinstance(o, dict):
                        oid = str(o.get("id") or o.get("key") or o.get("label") or "A").strip().upper()
                        otext = str(o.get("text") or o.get("value") or o.get("content") or "").strip()
                        norm_opts.append({"id": oid, "text": otext})
                    elif isinstance(o, str):
                        norm_opts.append({"id": chr(65 + len(norm_opts)), "text": o.strip()})
                    elif hasattr(o, "id") and hasattr(o, "text"):
                        norm_opts.append({"id": str(o.id).strip().upper(), "text": str(o.text).strip()})
                data["options"] = norm_opts

            # Normalize correct_option_id
            if not data.get("correct_option_id"):
                for alt_key in ["correct_answer", "answer", "correct", "correctOptionId", "correct_option"]:
                    if data.get(alt_key):
                        data["correct_option_id"] = str(data[alt_key]).strip().upper()
                        break
            if not data.get("correct_option_id"):
                data["correct_option_id"] = "A"

            if not data.get("explanation"):
                data["explanation"] = "Correct answer determined by curriculum standards."
        return data

    @model_validator(mode="after")
    def populate_question_text(self) -> "LLMQuizQuestion":
        if not self.question_text and self.question:
            self.question_text = self.question
        elif not self.question and self.question_text:
            self.question = self.question_text
        if not self.question_text:
            self.question_text = "Question"
        return self


class LLMQuizResponse(BaseModel):
    questions: List[LLMQuizQuestion] = Field(..., description="List of generated MCQ questions")



LLMQuizBatch = LLMQuizResponse


class QuizGeneratorService:
    @classmethod
    async def extract_study_context(
        cls,
        db: AsyncSession,
        project: Project,
        session_id: Optional[uuid.UUID],
        document_ids: Optional[List[uuid.UUID]],
    ) -> str:
        """
        Extracts grounding context from project metadata, student learning profile weaknesses,
        session transcripts/memory, past quiz mistakes, and attached documents.
        """
        context_parts: List[str] = []

        # 1. Project Level Context
        context_parts.append(f"PROJECT OVERVIEW:\n- Subject: {project.subject or project.name}\n- Curriculum: {project.curriculum or 'Standard'}\n- Grade Level: {project.grade_level or 'Not specified'}\n- Language: {project.language.value if hasattr(project.language, 'value') else project.language}\n- Prior Knowledge: {project.prior_knowledge.value if hasattr(project.prior_knowledge, 'value') else project.prior_knowledge}")

        # 2. Student Learning Profile & Diagnosed Weaknesses
        profile_stmt = select(UserLearningProfile).filter(UserLearningProfile.user_id == project.user_id)
        profile_res = await db.execute(profile_stmt)
        profile = profile_res.scalars().first()

        weakness_notes: List[str] = []
        if profile:
            if profile.weaknesses and profile.weaknesses.strip():
                weakness_notes.append(f"- Student Diagnosed Weaknesses / Struggle Areas: {profile.weaknesses.strip()}")
            if profile.strengths and profile.strengths.strip():
                weakness_notes.append(f"- Student Strengths: {profile.strengths.strip()}")
            if profile.goals and profile.goals.strip():
                weakness_notes.append(f"- Learning Goals: {profile.goals.strip()}")

        # 3. Analyze Historical Quiz Mistakes in this Project
        past_quizzes_stmt = (
            select(ProjectQuiz)
            .options(selectinload(ProjectQuiz.questions))
            .filter(ProjectQuiz.project_id == project.id, ProjectQuiz.user_id == project.user_id)
            .limit(10)
        )
        past_quizzes_res = await db.execute(past_quizzes_stmt)
        past_quizzes = past_quizzes_res.scalars().all()

        mistakes: List[str] = []
        for pq in past_quizzes:
            if pq.saved_answers and isinstance(pq.saved_answers, dict) and pq.questions:
                for q in pq.questions:
                    qid_str = str(q.id)
                    chosen = pq.saved_answers.get(qid_str)
                    if chosen and chosen != q.correct_option_id:
                        mistakes.append(f"• Concept/Topic: {q.topic or 'General'} - Missed question: '{q.question_text[:120]}...' (Student chose: {chosen}, Expected: {q.correct_option_id})")

        if mistakes:
            weakness_notes.append("- Prior Quiz Mistakes in Workspace (Only reinforce if directly relevant to the requested quiz topic):\n  " + "\n  ".join(mistakes[:6]))

        if weakness_notes:
            context_parts.append("\nSTUDENT PROFILE & WEAKNESSES TO TARGET:\n" + "\n".join(weakness_notes))

        # 4. Session Context (if provided)
        if session_id:
            session_stmt = (
                select(SessionModel)
                .filter(SessionModel.id == session_id, SessionModel.user_id == project.user_id)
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
                        context_parts.append(f"- Detected Areas of Confusion / Misconceptions: {memory.detected_misconceptions}")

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

        # 5. Document Context (if provided)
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
                        extracted, _ = await _extract_single_doc(d, query="", start_page=1, end_page=50)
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
        3. Generates 10 to 200 MCQ questions in managed batches.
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

        BATCH_SIZE = 15
        num_batches = math.ceil(target_questions / BATCH_SIZE)

        system_instruction = (
            "You are an elite academic assessment designer and tutor across all disciplines."
            "Your task is to generate rigorous, formative, and educational multiple-choice questions (MCQs) strictly aligned with the requested topic and study context.\n\n"
            "STRICT QUESTION & PEDAGOGICAL RULES:\n"
            "1. PRIMARY FOCUS TOPIC (CRITICAL): The USER FOCUS PROMPT / TOPIC defines the exact and exclusive subject matter of the quiz (e.g., Arabic Language, Grammar, Biology, History, Computer Science, Literature, etc.). "
            "EVERY question stem, option, and explanation MUST be strictly relevant to this specific topic. Do NOT switch or drift to unrelated subjects (such as math or physics) from background workspace history or past mistakes.\n"
            f"2. TARGET LANGUAGE: Write all questions, options, and explanations in the requested LANGUAGE ({language_val}). If the topic is a language study (e.g. Arabic, French, English), formulate the exercises in that language adhering to correct linguistic rules.\n"
            "3. 4 PLAUSIBLE OPTIONS: Each question must have EXACTLY 4 distinct, plausible options labeled 'A', 'B', 'C', and 'D'.\n"
            "4. EXACTLY ONE CORRECT ANSWER: There must be exactly ONE unambiguously correct option.\n"
            "5. REALISTIC DISTRACTORS: Distractors (wrong options) must reflect common conceptual misconceptions in the subject, never silly, joke, or trivially obvious answers.\n"
            "6. PEDAGOGICAL EXPLANATIONS: Provide a clear, thorough explanation for each question explaining why the correct choice is right and clarifying misconceptions with reference to relevant study context.\n"
            f"7. LEVEL & CURRICULUM: Match Difficulty: {diff_val.upper()}, Curriculum: {curriculum_val}, Grade Level: {grade_val}.\n"
            "8. NOVELTY & DEPTH: Ensure questions are diverse, testing different subtopics and cognitive levels (recall, comprehension, analysis, application), without repeating stems or options.\n"
            "9. FORMULAS & SYMBOLS (ONLY WHEN RELEVANT): If and only if the specific subject matter naturally contains mathematical or scientific equations, format them in standard LaTeX enclosed in dollar signs (e.g. '$E = mc^2$'). For non-mathematical subjects (like languages, grammar, history, literature, philosophy), do NOT introduce artificial mathematical formulas.\n"
            "11. GROUNDING: When source documents or transcripts are provided in the study context, substantiate questions with that material.\n\n"
            "OUTPUT JSON SCHEMA:\n"
            "You MUST output strictly a valid JSON object with a 'questions' key containing an array of question objects:\n"
            "{\n"
            '  "questions": [\n'
            "    {\n"
            '      "question_text": "...",\n'
            '      "options": [\n'
            '        {"id": "A", "text": "..."},\n'
            '        {"id": "B", "text": "..."},\n'
            '        {"id": "C", "text": "..."},\n'
            '        {"id": "D", "text": "..."}\n'
            "      ],\n"
            '      "correct_option_id": "A",\n'
            '      "explanation": "...",\n'
            '      "topic": "...",\n'
            '      "difficulty": "medium",\n'
            '      "estimated_seconds": 60\n'
            "    }\n"
            "  ]\n"
            "}"
        )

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
                    f"TARGET SUBJECT & FOCUS TOPIC: '{payload.prompt}'\n"
                    f"TARGET LANGUAGE: {language_val}\n"
                    f"DIFFICULTY LEVEL: {diff_val.upper()}\n"
                    f"ACADEMIC LEVEL: {grade_val} ({curriculum_val})\n"
                    f"REQUIRED QUESTIONS IN THIS BATCH: {questions_in_this_batch}\n"
                    f"{batch_focus_notes}\n\n"
                    f"STUDY CONTEXT & GROUNDING MATERIALS:\n{context_str}\n\n"
                    f"Generate {questions_in_this_batch} high-quality MCQ questions strictly focused on '{payload.prompt}' in {language_val} as a valid JSON object matching the schema."
                )

                batch_result = await cls._generate_batch(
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
                # Clamp estimated seconds to realistic bounds (15 - 300)
                est_sec = max(15, min(300, int(est_sec)))

                q_text = (q.question_text or q.question or "").strip()
                q_model = QuizQuestion(
                    quiz_id=quiz.id,
                    question_order=order,
                    question_text=q_text,
                    options=clean_options,
                    correct_option_id=clean_correct_id,
                    explanation=q.explanation.strip(),
                    difficulty=q.difficulty or diff_val,
                    topic=q.topic or payload.prompt,
                    estimated_seconds=est_sec,
                )
                question_models.append(q_model)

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
        Opens an isolated AsyncSession to prevent holding long-lived transactions.
        """
        if session_factory is None:
            from app.db.connection import SessionLocal
            session_factory = SessionLocal

        async with session_factory() as db:
            try:
                await cls.generate_quiz_questions(
                    db=db,
                    quiz_id=quiz_id,
                    user_id=user_id,
                    project_id=project_id,
                    payload=payload,
                )
            except Exception as e:
                logger.error(f"[QuizGeneratorService] Background generation failed for quiz {quiz_id}: {e}", exc_info=True)

