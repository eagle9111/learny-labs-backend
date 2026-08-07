import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_lesson_plan import SessionLessonPlan
import json

logger = logging.getLogger(__name__)

class LessonPlanPipelineService:
    async def get_lesson_plan_context(self, db: AsyncSession | None, session_id: str) -> str:
        """
        Retrieves the lesson plan for the session and formats it as a prompt section.
        """
        if not db or not session_id:
            return ""

        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
            plan = res.scalars().first()

            if not plan:
                return ""

            try:
                plan_steps = json.loads(str(plan.plan_json))
            except Exception:
                return ""

            if not plan_steps:
                return ""

            prompt = (
                "<lesson_plan>\n"
                "You are following a structured lesson plan. Your role is to teach through each step proactively — "
                "explain the concept, place visuals on the board, quiz the student, and advance to the next step when mastery is demonstrated.\n\n"
                "Current Plan:\n"
            )

            for step_data in plan_steps:
                step_idx = step_data.get("step", 0)
                is_current = (step_idx - 1) == plan.current_step
                is_next = (step_idx - 1) == (plan.current_step + 1)

                if is_current:
                    prompt += f"CURRENT STEP (Step {step_idx}): {step_data.get('topic')} — {step_data.get('objective')}\n"
                elif is_next:
                    prompt += f"NEXT STEP (Step {step_idx}): {step_data.get('topic')} — {step_data.get('objective')}\n"

            prompt += (
                f"\nTotal Steps: {len(plan_steps)}\n"
                "Teach the current step proactively. "
                "If the student asks a question unrelated to the current step, address it and return to the plan. "
                "Do not wait for the student to prompt you — you are the driver of this lesson.\n"
                "</lesson_plan>"
            )

            return prompt
        except Exception as e:
            logger.warning(f"[LessonPlanPipelineService] Failed to load lesson plan context: {e}")
            return ""

lesson_plan_pipeline_service = LessonPlanPipelineService()
