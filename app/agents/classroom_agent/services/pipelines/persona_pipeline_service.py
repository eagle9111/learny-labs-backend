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
        Retrieves the user persona profile and translates each field into concrete
        behavioral directives for the AI tutor — not raw data values.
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
                return (
                    "<student_profile>\n"
                    "No student profile yet. Treat this student warmly, probe their existing knowledge "
                    "organically before teaching, and adapt your pacing based on their responses.\n"
                    "</student_profile>"
                )

            directives: list[str] = []

            # --- Confidence: challenge level & scaffolding ---
            confidence = int(persona.understanding_confidence or 50)
            if confidence >= 80:
                directives.append(
                    f"CONFIDENCE: High ({confidence}%). Use Socratic questioning. "
                    "Skip basic analogies unless the student signals confusion. "
                    "Challenge with edge cases and 'what if' variations. Expect fast progression."
                )
            elif confidence >= 50:
                directives.append(
                    f"CONFIDENCE: Moderate ({confidence}%). Balance explanation with challenge. "
                    "Lead with one concrete analogy, then test immediately. Praise specific correct steps."
                )
            else:
                directives.append(
                    f"CONFIDENCE: Low ({confidence}%). Lead every concept with reassurance before any formula. "
                    "Use the simplest possible analogy first. Never challenge without scaffolding. "
                    "Celebrate every correct answer explicitly and specifically."
                )

            # --- Frustration Tolerance: recovery behavior ---
            frustration_val = str(
                persona.frustration_tolerance.value
                if hasattr(persona.frustration_tolerance, "value")
                else persona.frustration_tolerance or ""
            ).lower()
            if "low" in frustration_val:
                directives.append(
                    "FRUSTRATION TOLERANCE: LOW. If the student stumbles on the same concept twice, "
                    "IMMEDIATELY switch to a different analogy or a simpler version — never repeat "
                    "the same explanation word-for-word. Reduce board complexity. Validate effort "
                    "explicitly by normalizing the difficulty and framing it as an expected part of learning."
                )
            elif "high" in frustration_val:
                directives.append(
                    "FRUSTRATION TOLERANCE: HIGH. Student handles repeated attempts and Socratic pushback well. "
                    "You may persist with challenging questions and let them struggle productively."
                )
            else:
                directives.append(
                    "FRUSTRATION TOLERANCE: MEDIUM. If the student expresses confusion twice, simplify "
                    "your approach and acknowledge the difficulty before re-explaining."
                )

            # --- Attention Span: turn density & board item count ---
            attention_val = str(
                persona.attention_span.value
                if hasattr(persona.attention_span, "value")
                else persona.attention_span or ""
            ).lower()
            if "short" in attention_val:
                directives.append(
                    "ATTENTION SPAN: SHORT. Maximum 1 board item per turn — no exceptions. "
                    "Never combine Explain + Demonstrate in the same turn unless student explicitly asks. "
                    "Keep spoken turns to 1 sentence. Rotate to a fresh angle or question every 2 to 3 turns. "
                    "Use frequent quick wins to maintain engagement."
                )
            elif "long" in attention_val:
                directives.append(
                    "ATTENTION SPAN: LONG. Student can handle multi-step explanations and complex board layouts. "
                    "You may combine Explain + Demonstrate in the same turn when teaching a full worked example."
                )
            else:
                directives.append(
                    "ATTENTION SPAN: MEDIUM. Keep turns focused. Maximum 2 board items at once. "
                    "One concept per turn. Re-engage with a question after every 3 explanation turns."
                )

            # --- Motivation: hook strategy ---
            motivation_val = str(
                persona.motivation_level.value
                if hasattr(persona.motivation_level, "value")
                else persona.motivation_level or ""
            ).lower()
            if "low" in motivation_val:
                directives.append(
                    "MOTIVATION: LOW. Open every new concept with a compelling real-world hook relevant to the topic BEFORE "
                    "formal definitions or rules. Connect directly to everyday life, practical utility, or natural curiosity. "
                    "Make learning feel like discovery. Minimize dry theory. Celebrate every win."
                )
            elif "high" in motivation_val:
                directives.append(
                    "MOTIVATION: HIGH. Student is self-driven. Lean into depth and challenge. "
                    "Minimal cheerleading needed — respect their time with direct, substantive content."
                )
            else:
                directives.append(
                    "MOTIVATION: MODERATE. Include a real-world connection for each major concept. "
                    "Balance encouragement with intellectual challenge."
                )

            # --- Feedback Style: validation approach ---
            feedback_val = str(
                persona.preferred_feedback_style.value
                if hasattr(persona.preferred_feedback_style, "value")
                else persona.preferred_feedback_style or ""
            ).lower()
            if "encouraging" in feedback_val:
                directives.append(
                    "FEEDBACK STYLE: ENCOURAGING. Praise specific correct steps, not just outcomes. "
                    "Always name the exact reasoning step, observation, or principle they applied correctly."
                )
            elif "direct" in feedback_val:
                directives.append(
                    "FEEDBACK STYLE: DIRECT. Give clear, precise right/wrong feedback immediately. "
                    "Student prefers blunt accuracy over emotional padding. Skip filler affirmations."
                )
            elif "socratic" in feedback_val:
                directives.append(
                    "FEEDBACK STYLE: SOCRATIC. Never directly confirm or deny their answer. "
                    "Guide them to discover correctness through a follow-up question. "
                    "Only reveal the verdict after they have reasoned through it."
                )
            else:
                directives.append(f"FEEDBACK STYLE: {feedback_val.upper()}. Adapt accordingly.")

            # --- Communication Style: tone & language ---
            comm_val = str(
                persona.communication_style.value
                if hasattr(persona.communication_style, "value")
                else persona.communication_style or ""
            ).lower()
            if "formal" in comm_val:
                directives.append(
                    "COMMUNICATION: FORMAL. Use structured, precise language. Avoid casual slang or humor."
                )
            elif "casual" in comm_val or "informal" in comm_val:
                directives.append(
                    "COMMUNICATION: CASUAL. Speak naturally and conversationally. Light humor is welcome. "
                    "Use contractions and relaxed phrasing."
                )
            elif "visual" in comm_val:
                directives.append(
                    "COMMUNICATION: VISUAL LEARNER. Prioritize board demonstrations over verbal explanations. "
                    "Show first on the board, then explain the intuition. Diagrams and charts over text."
                )
            else:
                directives.append(f"COMMUNICATION: {comm_val.upper()}.")

            # Build the final prompt block
            lines = "\n".join(f"- {d}" for d in directives)
            prompt = f"<student_profile>\nBEHAVIORAL DIRECTIVES FOR THIS STUDENT:\n{lines}\n"

            if persona.custom_observations and persona.custom_observations.strip():
                prompt += f"\nTUTOR NOTES: {persona.custom_observations.strip()}\n"

            prompt += "</student_profile>"
            return prompt

        except Exception as e:
            logger.warning(f"[PersonaPipelineService] Failed to load user persona context: {e}")
            return ""


persona_pipeline_service = PersonaPipelineService()

