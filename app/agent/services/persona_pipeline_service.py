import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.user_persona_profile import UserPersonaProfile
from app.models.session import Session as SessionModel

logger = logging.getLogger(__name__)

class PersonaPipelineService:
    async def get_persona_context(self, db: AsyncSession | None, session_id: str) -> str:
        """
        Retrieves the user persona profile and formats it as a prompt section for the AI tutor to understand the student.
        """
        if not db or not session_id:
            return ""

        try:
            s_uuid = uuid.UUID(session_id)
            res_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session = res_sess.scalars().first()
            if not session:
                return ""

            user_id = session.user_id
            res_pers = await db.execute(select(UserPersonaProfile).filter(UserPersonaProfile.user_id == user_id))
            persona = res_pers.scalars().first()

            if not persona:
                # Default fallback if no profile exists
                return (
                    "<user_persona>\n"
                    "The AI has not yet established a confident profile of this student.\n"
                    "</user_persona>"
                )

            prompt = (
                "<user_persona>\n"
                f"Understanding Confidence: {persona.understanding_confidence}%\n"
                f"Frustration Tolerance: {persona.frustration_tolerance.value}\n"
                f"Attention Span: {persona.attention_span.value}\n"
                f"Motivation Level: {persona.motivation_level.value}\n"
                f"Preferred Feedback Style: {persona.preferred_feedback_style.value}\n"
                f"Communication Style: {persona.communication_style.value}\n"
            )

            if persona.custom_observations and persona.custom_observations.strip():
                prompt += f"Observations: {persona.custom_observations.strip()}\n"

            prompt += "</user_persona>"

            return prompt
        except Exception as e:
            logger.warning(f"[PersonaPipelineService] Failed to load user persona context: {e}")
            return ""

persona_pipeline_service = PersonaPipelineService()
