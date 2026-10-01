import logging
import uuid
import asyncio
from typing import Dict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.exc import IntegrityError
from app.db.connection import SessionLocal as AsyncSessionLocal
from app.models.session import Session as SessionModel
from app.models.project import Project
from app.models.session_lesson_plan import SessionLessonPlan
from app.common.enums import LessonPlanStatus
import json
import traceback

logger = logging.getLogger(__name__)

# Fallback lesson plan in case generation fails
FALLBACK_PLAN = json.dumps([
    {
        "step": 1,
        "topic": "Introduction & Baseline",
        "objective": "Introduce the topic and assess current understanding",
        "content_types": ["text"]
    },
    {
        "step": 2,
        "topic": "Core Concept Breakdown",
        "objective": "Explain the core concepts clearly with examples",
        "content_types": ["text", "json_table"]
    },
    {
        "step": 3,
        "topic": "Practice & Application",
        "objective": "Apply the concepts to a problem or scenario",
        "content_types": ["json_quiz"]
    },
    {
        "step": 4,
        "topic": "Summary & Wrap Up",
        "objective": "Summarize key takeaways and close the lesson",
        "content_types": ["text"]
    }
])

DOCUMENT_FALLBACK_PLAN = json.dumps([
    {
        "step": 1,
        "topic": "Document Overview & Core Themes",
        "objective": "Introduce the primary thesis, context, and key arguments of the attached document",
        "content_types": ["text", "image"]
    },
    {
        "step": 2,
        "topic": "Textual Analysis & In-Depth Study",
        "objective": "Examine specific passages, evidence, data, and author arguments from the document",
        "content_types": ["text", "json_table"]
    },
    {
        "step": 3,
        "topic": "Comprehension & Examination Check",
        "objective": "Test understanding of key ideas and exam questions directly from the text",
        "content_types": ["json_quiz"]
    },
    {
        "step": 4,
        "topic": "Synthesis & Core Takeaways",
        "objective": "Synthesize the overarching conclusions and significance of the study material",
        "content_types": ["text"]
    }
])


class LessonPlanService:
    def __init__(self):
        self._session_locks: Dict[str, asyncio.Lock] = {}

    def _get_lock(self, session_id: str) -> asyncio.Lock:
        if session_id not in self._session_locks:
            self._session_locks[session_id] = asyncio.Lock()
        return self._session_locks[session_id]

    async def generate_lesson_plan(self, db: AsyncSession | None, session_id: str) -> SessionLessonPlan | None:
        """
        Generates a lesson plan for the session using the LLM and saves it to the database.
        Uses an isolated DB session and concurrency lock to avoid race conditions and identity map expiration.
        """
        lock = self._get_lock(session_id)
        async with lock:
            s_uuid = uuid.UUID(session_id)

            # Check if plan already exists in DB
            async with AsyncSessionLocal() as local_db:
                res = await local_db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
                existing_plan = res.scalars().first()
                if existing_plan:
                    return existing_plan

                # Get session and project context
                session = await local_db.get(SessionModel, s_uuid)
                if not session:
                    logger.error(f"[LessonPlanService] Session {session_id} not found.")
                    return None

                project = await local_db.get(Project, session.project_id) if session.project_id else None

                subject = project.subject if project else "General"
                grade_level = project.grade_level if project else "Not specified"
                prior_knowledge = getattr(project, 'prior_knowledge', "None provided")
                max_time = getattr(session, 'max_time_minutes', 15)
                learning_goal = getattr(session, 'learning_goal', "Core principles")

                from app.models.project_document import ProjectDocument
                docs_res = await local_db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == session.project_id)) if session.project_id else None
                project_docs = docs_res.scalars().all() if docs_res else []
                doc_titles = [d.filename for d in project_docs if getattr(d, 'filename', None)]

            if project_docs:
                system_instruction = (
                    "You are an expert collegiate curriculum designer. The student has uploaded specific study materials/documents: "
                    f"{', '.join(doc_titles)}. "
                    "The lesson plan MUST be completely and exclusively centered on analyzing, understanding, and mastering "
                    "the contents of these attached study documents. Every single step must focus on the themes, chapters, "
                    "arguments, formulas, or exercises in the attached documents. "
                    "CRITICAL: Do NOT generate steps for generic language, alphabet basics, grammar, or unrelated subjects. "
                    "The steps must reflect collegiate-level analysis of the attached documents. "
                    "The lesson plan MUST be a JSON array of steps, where each step is an object with "
                    "'step' (integer), 'topic' (string), 'objective' (string), and 'content_types' (array of strings, e.g., 'text', 'json_quiz', 'image'). "
                    "Do NOT include any markdown formatting like ```json in the output, just the raw JSON array."
                )
                user_prompt = (
                    f"Primary Study Documents: {', '.join(doc_titles)}\n"
                    f"Subject Context: {subject}\n"
                    f"Academic Grade Level: {grade_level}\n"
                    f"Session Length: {max_time} minutes\n"
                    f"Learning Goal: {learning_goal}\n\n"
                    "Generate a structured collegiate lesson plan strictly based on analyzing these attached documents."
                )
                generated_plan_json = DOCUMENT_FALLBACK_PLAN
            else:
                system_instruction = (
                    "You are an expert curriculum designer. Based on the provided subject, grade level, "
                    "prior knowledge, session length, and learning goal, generate a structured lesson plan. "
                    "The lesson plan MUST be a JSON array of steps, where each step is an object with "
                    "'step' (integer), 'topic' (string), 'objective' (string), and 'content_types' (array of strings, e.g., 'text', 'json_quiz', 'image'). "
                    "Do NOT include any markdown formatting like ```json in the output, just the raw JSON array."
                )
                user_prompt = (
                    f"Subject: {subject}\n"
                    f"Grade Level: {grade_level}\n"
                    f"Student Prior Knowledge: {prior_knowledge}\n"
                    f"Session Length: {max_time} minutes\n"
                    f"Learning Goal: {learning_goal}\n\n"
                    "Generate the lesson plan."
                )
                generated_plan_json = FALLBACK_PLAN
            total_steps = 4

            try:
                from app.core.llm import llm_service

                plan_data = await asyncio.wait_for(
                    llm_service.generate_json_from_prompt(
                        prompt=user_prompt,
                        system_instruction=system_instruction,
                        temperature=0.4,
                    ),
                    timeout=8.0
                )

                if isinstance(plan_data, list) and len(plan_data) > 0:
                    generated_plan_json = json.dumps(plan_data)
                    total_steps = len(plan_data)
                elif isinstance(plan_data, dict) and "steps" in plan_data and isinstance(plan_data["steps"], list):
                    generated_plan_json = json.dumps(plan_data["steps"])
                    total_steps = len(plan_data["steps"])
                else:
                    logger.warning(f"[LessonPlanService] LLM returned invalid format, using fallback.")
            except asyncio.TimeoutError:
                logger.warning(f"[LessonPlanService] LLM generation timed out after 8s for session {session_id}, using fallback plan.")
            except Exception as e:
                logger.error(f"[LessonPlanService] Failed to generate lesson plan: {e}")
                logger.error(traceback.format_exc())

            # Save to database in an isolated session with race-condition safety
            async with AsyncSessionLocal() as save_db:
                try:
                    new_plan = SessionLessonPlan(
                        session_id=s_uuid,
                        plan_json=generated_plan_json,
                        current_step=0,
                        total_steps=total_steps,
                        status=LessonPlanStatus.ACTIVE
                    )
                    save_db.add(new_plan)
                    await save_db.commit()
                    await save_db.refresh(new_plan)
                    logger.info(f"[LessonPlanService] Lesson plan generated for session {session_id} with {total_steps} steps.")
                    return new_plan
                except IntegrityError:
                    await save_db.rollback()
                    logger.info(f"[LessonPlanService] Concurrent insert detected for session {session_id}, loading existing plan.")
                    res_conflict = await save_db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
                    return res_conflict.scalars().first()
                except Exception as e:
                    logger.error(f"[LessonPlanService] DB Error saving lesson plan: {e}")
                    await save_db.rollback()
                    return None

    async def advance_step(self, db: AsyncSession | None, session_id: str) -> bool:
        """
        Advances the current step of the lesson plan.
        Marks as completed if advancing past the last step.
        Returns True if advanced, False otherwise.
        """
        try:
            s_uuid = uuid.UUID(session_id)
            async with AsyncSessionLocal() as local_db:
                res = await local_db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
                plan = res.scalars().first()

                if not plan or plan.status == LessonPlanStatus.COMPLETED:
                    return False

                if plan.current_step < (plan.total_steps - 1):
                    plan.current_step += 1
                    logger.info(f"[LessonPlanService] Advanced lesson plan to step {plan.current_step + 1}/{plan.total_steps}")
                else:
                    plan.status = LessonPlanStatus.COMPLETED
                    logger.info(f"[LessonPlanService] Lesson plan completed.")

                await local_db.commit()
                return True
        except Exception as e:
            logger.error(f"[LessonPlanService] Failed to advance lesson plan step: {e}")
            return False

lesson_plan_service = LessonPlanService()
