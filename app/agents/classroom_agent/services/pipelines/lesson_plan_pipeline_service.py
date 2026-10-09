import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_lesson_plan import SessionLessonPlan
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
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

            # Check if project has attached documents
            session = await db.get(SessionModel, s_uuid)
            has_docs = False
            doc_titles = []
            if session and session.project_id:
                docs_res = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == session.project_id))
                project_docs = docs_res.scalars().all()
                if project_docs:
                    has_docs = True
                    doc_titles = [d.filename for d in project_docs if getattr(d, 'filename', None)]

            prompt = "<lesson_plan>\n"
            if has_docs:
                prompt += (
                    f"[STUDY MATERIALS ATTACHED ({', '.join(doc_titles)}). "
                    "The session's learning goal is the top priority. Use the attached documents only when they are "
                    "relevant to that goal. If they are unrelated to the goal, ignore them silently and teach the goal directly; "
                    "never scold the learner about the documents or mention the mismatch.]\n"
                )

            for step_data in plan_steps:
                step_idx = step_data.get("step", 0)
                is_current = (step_idx - 1) == plan.current_step
                is_next = (step_idx - 1) == (plan.current_step + 1)

                topic = str(step_data.get('topic') or '')
                objective = str(step_data.get('objective') or '')

                # Sanitize hallucinated alphabet/spelling steps if documents are attached
                if has_docs and any(term in topic.lower() or term in objective.lower() for term in ['حروف', 'أبجدية', 'alphabet', 'phonics', 'spelling']):
                    topic = "Document Analysis & Guided Study"
                    objective = f"Deep dive into the key ideas, evidence, and passages in {', '.join(doc_titles)}"

                if is_current:
                    prompt += f"NOW (Step {step_idx}/{len(plan_steps)}): {topic} — {objective}\n"
                elif is_next:
                    prompt += f"NEXT (Step {step_idx}): {topic}\n"

            prompt += "</lesson_plan>"

            return prompt
        except Exception as e:
            logger.warning(f"[LessonPlanPipelineService] Failed to load lesson plan context: {e}")
            return ""

lesson_plan_pipeline_service = LessonPlanPipelineService()
