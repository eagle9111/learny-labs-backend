import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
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


class LessonPlanService:
    async def generate_lesson_plan(self, db: AsyncSession, session_id: str) -> SessionLessonPlan | None:
        """
        Generates a lesson plan for the session using the LLM and saves it to the database.
        Returns the created SessionLessonPlan object.
        """
        s_uuid = uuid.UUID(session_id)
        
        # Check if plan already exists
        res = await db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
        existing_plan = res.scalars().first()
        if existing_plan:
            return existing_plan
            
        # Get session and project context
        session = await db.get(SessionModel, s_uuid)
        if not session:
            logger.error(f"[LessonPlanService] Session {session_id} not found.")
            return None
            
        project = await db.get(Project, session.project_id)
            
        # Construct the context
        subject = project.subject if project else "General"
        grade_level = project.grade_level if project else "Not specified"
        prior_knowledge = getattr(project, 'prior_knowledge', "None provided")
        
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
            f"Session Length: {session.max_time_minutes} minutes\n"
            f"Learning Goal: {session.learning_goal}\n\n"
            "Generate the lesson plan."
        )
        
        generated_plan_json = FALLBACK_PLAN
        total_steps = 4

        try:
            from app.core.llm import llm_service
            
            plan_data = await llm_service.generate_json_from_prompt(
                prompt=user_prompt,
                system_instruction=system_instruction,
                temperature=0.4,
            )
            
            # Basic validation
            if isinstance(plan_data, list) and len(plan_data) > 0:
                generated_plan_json = json.dumps(plan_data)
                total_steps = len(plan_data)
            elif isinstance(plan_data, dict) and "steps" in plan_data and isinstance(plan_data["steps"], list):
                generated_plan_json = json.dumps(plan_data["steps"])
                total_steps = len(plan_data["steps"])
            else:
                logger.warning(f"[LessonPlanService] LLM returned invalid format, using fallback.")
        except Exception as e:
            logger.error(f"[LessonPlanService] Failed to generate lesson plan: {e}")
            logger.error(traceback.format_exc())
            
        try:
            new_plan = SessionLessonPlan(
                session_id=s_uuid,
                plan_json=generated_plan_json,
                current_step=0,
                total_steps=total_steps,
                status=LessonPlanStatus.ACTIVE
            )
            db.add(new_plan)
            await db.commit()
            await db.refresh(new_plan)
            logger.info(f"[LessonPlanService] Lesson plan generated for session {session_id} with {total_steps} steps.")
            return new_plan
        except Exception as e:
            logger.error(f"[LessonPlanService] DB Error saving lesson plan: {e}")
            await db.rollback()
            return None

    async def advance_step(self, db: AsyncSession, session_id: str) -> bool:
        """
        Advances the current step of the lesson plan.
        Marks as completed if advancing past the last step.
        Returns True if advanced, False otherwise.
        """
        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
            plan = res.scalars().first()
            
            if not plan or plan.status == LessonPlanStatus.COMPLETED:
                return False
                
            if plan.current_step < (plan.total_steps - 1):
                plan.current_step += 1
                logger.info(f"[LessonPlanService] Advanced lesson plan to step {plan.current_step + 1}/{plan.total_steps}")
            else:
                plan.status = LessonPlanStatus.COMPLETED
                logger.info(f"[LessonPlanService] Lesson plan completed.")
                
            await db.commit()
            return True
        except Exception as e:
            logger.error(f"[LessonPlanService] Failed to advance lesson plan step: {e}")
            return False

lesson_plan_service = LessonPlanService()
