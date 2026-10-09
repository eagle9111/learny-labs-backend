from typing import Optional, Any
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload
from app.models.session import Session as SessionModel

class ScopePipelineService:
    async def get_scope_context(self, db: AsyncSession | None, session_id: str) -> str:
        if not db or not session_id:
            return ""
        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(
                select(SessionModel)
                .options(joinedload(SessionModel.project))
                .filter(SessionModel.id == s_uuid)
            )
            session = res.scalars().first()
            if session:
                return self.build_scope_prompt(session.project, session)
            return self.build_scope_prompt(None)
        except Exception:
            return ""

    @staticmethod
    def build_scope_prompt(project: Any, session: Any = None) -> str:
        """
        Builds the personalization and learning objective context prompt for the AI tutor.
        Learny Labs is domain-agnostic: supports any topic, craft, language, skill, or discipline.
        """
        learning_goal = getattr(session, 'learning_goal', None) if session else None
        goal_str = str(learning_goal or "").strip()
        
        goal_section = f"Session Learning Goal: {goal_str}\n" if goal_str else ""

        pedagogical_mandate = (
            "LEARNER-CENTERED PERSONALIZATION:\n"
            "- Adapt dynamically to the learner's responses, maturity, and pacing.\n"
            "- Learny Labs teaches ANYTHING: creative arts, practical skills, languages, philosophy, business, technology, sciences, humanities, or specialized crafts.\n"
            "- Never assume a subject is limited to STEM or formal schooling. Elevate the session around practical empowerment and intuitive breakthroughs.\n"
            "- If the initial session goal is broad, open-ended, or ambiguous (e.g. single-word or open-ended goals), do not invent or assume an arbitrary exercise. Instead, ask the student to clarify their specific focus in Turn 1, post structured pathways on the board, and call update_learning_goal once confirmed."
        )

        return f"{goal_section}{pedagogical_mandate}".strip()

scope_pipeline_service = ScopePipelineService()
