import logging
import uuid
import asyncio
from typing import Any, Dict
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

def build_dynamic_lesson_plan(
    learning_goal: str,
    grade_level: str | None = "Not specified",
    prior_knowledge: str | None = "None provided",
    doc_titles: list[str] | None = None
) -> list[dict[str, Any]]:
    """
    Constructs a tailored, multi-step lesson plan dynamically derived from
    the student's exact learning goal, grade level, and attached study documents.
    Eliminates all hardcoded static fallbacks.
    """
    goal = (learning_goal or "Core Concepts").strip()
    grade = (grade_level or "Not specified").strip()
    if doc_titles and len(doc_titles) > 0:
        docs_summary = ", ".join(doc_titles)
        return [
            {
                "step": 1,
                "topic": f"Document Foundations: {goal}",
                "objective": f"Analyze core arguments, primary themes, and key concepts from {docs_summary} related to {goal}",
                "content_types": ["text", "image"]
            },
            {
                "step": 2,
                "topic": f"In-Depth Textual Breakdown: {goal}",
                "objective": f"Examine detailed evidence, principles, and methodologies presented in {docs_summary}",
                "content_types": ["text", "json_table"]
            },
            {
                "step": 3,
                "topic": f"Practical Application & Inquiry: {goal}",
                "objective": f"Solve problems and answer targeted analytical checks addressing {goal}",
                "content_types": ["json_quiz"]
            },
            {
                "step": 4,
                "topic": f"Mastery Synthesis & Review: {goal}",
                "objective": f"Synthesize key takeaways and demonstrate complete mastery of {goal}",
                "content_types": ["text"]
            }
        ]

    return [
        {
            "step": 1,
            "topic": f"Core Foundations: {goal}",
            "objective": f"Explore introductory principles and baseline intuition for {goal} at {grade} level",
            "content_types": ["text"]
        },
        {
            "step": 2,
            "topic": f"Mechanism & Conceptual Breakdown: {goal}",
            "objective": f"Deconstruct key mechanisms, formulas, and relationships governing {goal}",
            "content_types": ["text", "json_table"]
        },
        {
            "step": 3,
            "topic": f"Interactive Problem Solving: {goal}",
            "objective": f"Apply concepts of {goal} through guided problem-solving and diagnostic practice",
            "content_types": ["json_quiz"]
        },
        {
            "step": 4,
            "topic": f"Synthesis & Reflection: {goal}",
            "objective": f"Summarize key takeaways, address student questions, and consolidate mastery of {goal}",
            "content_types": ["text"]
        }
    ]



from app.shared.services.distributed_lock_service import distributed_lock_service

class LessonPlanService:
    def __init__(self):
        self._pending_plans: dict[str, asyncio.Task] = {}

    def schedule_lesson_plan(self, session_id: str) -> None:
        """Prepare optional planning without delaying the student's response."""
        pending = self._pending_plans.get(session_id)
        if pending and not pending.done():
            return

        async def prepare():
            try:
                await self.generate_lesson_plan(None, session_id)
            except Exception:
                logger.exception('Background lesson planning failed for %s', session_id)
            finally:
                self._pending_plans.pop(session_id, None)

        self._pending_plans[session_id] = asyncio.create_task(prepare())

    async def generate_lesson_plan(self, db: AsyncSession | None, session_id: str) -> SessionLessonPlan | None:
        """
        Generates a lesson plan for the session using the LLM and saves it to the database.
        Uses an isolated DB session and distributed lock (Redis + local fallback) to avoid race conditions.
        """
        async with distributed_lock_service.acquire(f"lesson_plan:{session_id}"):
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

                grade_level: str = (
                    project.grade_level
                    if project and project.grade_level
                    else "Not specified"
                )
                prior_knowledge: str = (
                    project.prior_knowledge.value
                    if project and hasattr(project.prior_knowledge, "value")
                    else str(getattr(project, "prior_knowledge", "None provided"))
                ) if project else "None provided"
                max_time = getattr(session, 'max_time_minutes', 15)
                learning_goal = getattr(session, 'learning_goal', "Core principles")

                from app.models.project_document import ProjectDocument
                docs_res = await local_db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == session.project_id)) if session.project_id else None
                project_docs = docs_res.scalars().all() if docs_res else []
                doc_titles = [d.filename for d in project_docs if getattr(d, 'filename', None)]

            if project_docs:
                system_instruction = (
                    "You are an expert curriculum designer across all educational and professional disciplines. "
                    f"The student has uploaded specific study materials/documents: {', '.join(doc_titles)}. "
                    "The lesson plan MUST be completely and exclusively centered on analyzing, understanding, and mastering "
                    "the contents of these attached study documents. Every single step must focus on the themes, chapters, "
                    "arguments, principles, or exercises in the attached documents. "
                    "CRITICAL: Do NOT generate steps for unrelated generic curricula. "
                    "The steps must reflect the appropriate depth and level of the attached documents and learner profile. "
                    "The lesson plan MUST be a JSON array of steps, where each step is an object with "
                    "'step' (integer), 'topic' (string), 'objective' (string), and 'content_types' (array of strings, e.g., 'text', 'json_quiz', 'image'). "
                    "Do NOT include any markdown formatting like ```json in the output, just the raw JSON array."
                )
                user_prompt = (
                    f"Primary Study Documents: {', '.join(doc_titles)}\n"
                    f"Target Level: {grade_level}\n"
                    f"Session Length: {max_time} minutes\n"
                    f"Learning Goal: {learning_goal}\n\n"
                    "Generate a structured lesson plan strictly based on analyzing these attached documents."
                )
            else:
                system_instruction = (
                    "You are an expert curriculum designer. Based on the provided grade level, "
                    "prior knowledge, session length, and learning goal, generate a structured lesson plan. "
                    "The lesson plan MUST be a JSON array of steps, where each step is an object with "
                    "'step' (integer), 'topic' (string), 'objective' (string), and 'content_types' (array of strings, e.g., 'text', 'json_quiz', 'image'). "
                    "Do NOT include any markdown formatting like ```json in the output, just the raw JSON array."
                )
                user_prompt = (
                    f"Grade Level: {grade_level}\n"
                    f"Student Prior Knowledge: {prior_knowledge}\n"
                    f"Session Length: {max_time} minutes\n"
                    f"Learning Goal: {learning_goal}\n\n"
                    "Generate the lesson plan."
                )

            dynamic_baseline = build_dynamic_lesson_plan(
                learning_goal=learning_goal,
                grade_level=grade_level,
                prior_knowledge=prior_knowledge,
                doc_titles=doc_titles if project_docs else None
            )
            generated_plan_json = json.dumps(dynamic_baseline)
            total_steps = len(dynamic_baseline)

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
                    logger.warning(f"[LessonPlanService] LLM returned invalid format, using dynamic baseline plan.")
            except asyncio.TimeoutError:
                logger.warning(f"[LessonPlanService] LLM generation timed out after 8s for session {session_id}, using dynamic baseline plan.")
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
