import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.models.session_lesson_plan import SessionLessonPlan
from app.models.session_report import SessionReport
from app.models.session_transcript import SessionTranscript
import json
import traceback

logger = logging.getLogger(__name__)

class SessionReportService:
    async def generate_session_report(self, db: AsyncSession, session_id: str) -> SessionReport | None:
        """
        Generates a post-session report summarizing what was learned, quiz results, and next steps.
        Saves it to the DB and returns the report.
        """
        from app.shared.services.llm_resilience_service import llm_resilience_service
        from app.core.llm_client import get_llm_client
        from app.core.config import get_settings
        from google.genai import types

        s_uuid = uuid.UUID(session_id)
        
        # Check if already generated
        res = await db.execute(select(SessionReport).filter(SessionReport.session_id == s_uuid))
        existing_report = res.scalars().first()
        if existing_report:
            return existing_report
            
        # Gather data
        res_session = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
        session = res_session.scalars().first()
        if not session:
            logger.error(f"[SessionReportService] Session {session_id} not found.")
            return None

        res_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
        memory = res_mem.scalars().first()

        res_plan = await db.execute(select(SessionLessonPlan).filter(SessionLessonPlan.session_id == s_uuid))
        lesson_plan = res_plan.scalars().first()

        res_trans = await db.execute(
            select(SessionTranscript)
            .filter(SessionTranscript.session_id == s_uuid)
            .order_by(SessionTranscript.created_at)
        )
        transcripts = res_trans.scalars().all()
        
        if not memory:
            logger.warning(f"[SessionReportService] No memory found for session {session_id}. Cannot generate meaningful report.")
            return None

        # Build prompt context
        plan_progress = ""
        if lesson_plan:
            if lesson_plan.status.value == "completed":
                plan_progress = f"Completed all {lesson_plan.total_steps} steps."
            else:
                plan_progress = f"Completed {lesson_plan.current_step} out of {lesson_plan.total_steps} steps."
                
        # Get the last 15 exchanges to give the LLM context of how it ended
        recent_transcripts = transcripts[-30:] if len(transcripts) > 30 else transcripts
        transcript_text = "\n".join([f"{t.sender.upper()}: {t.text}" for t in recent_transcripts])

        system_instruction = (
            "You are an expert educational assessor. Create a post-session learning report for a student based on their tutoring session data.\n\n"
            "Requirements:\n"
            "- Output a JSON object with these exact keys:\n"
            "  - 'topics_covered' (string, comma-separated list)\n"
            "  - 'topics_for_review' (string, comma-separated list based on misconceptions or failed quizzes)\n"
            "  - 'key_takeaways' (string, a 2-3 sentence summary of what was accomplished)\n"
            "  - 'suggested_next_steps' (string, actionable advice for the next session or homework)\n"
            "  - 'recommended_persona' (object, analyzing the student's behavior to build their User Persona Profile)\n"
            "    - 'understanding_confidence' (integer, 0-100, representing how well you feel you understand this student)\n"
            "    - 'frustration_tolerance' (string: low, medium, high)\n"
            "    - 'attention_span' (string: short, average, long)\n"
            "    - 'motivation_level' (string: low, medium, high)\n"
            "    - 'preferred_feedback_style' (string: direct, gentle, socratic)\n"
            "    - 'communication_style' (string: brief, detailed, expressive)\n"
            "    - 'custom_observations' (string, any specific free-form notes on how to best teach this student)\n"
            "  - 'recommended_learning_profile' (object, analyzing the student's learning style to build their User Learning Profile)\n"
            "    - 'learning_style' (string: visual, auditory, kinesthetic, reading_writing, unknown)\n"
            "    - 'preferred_pace' (string: slow, moderate, fast, adaptive)\n"
            "    - 'interests' (string, comma-separated list of topics they enjoy)\n"
            "    - 'strengths' (string, comma-separated list of strong areas)\n"
            "    - 'weaknesses' (string, comma-separated list of areas needing improvement)\n"
            "    - 'goals' (string, what they are trying to achieve)\n"
            "- Be encouraging but accurate. Do not output markdown, just the raw JSON."
        )

        user_prompt = (
            f"Learning Goal: {session.learning_goal}\n"
            f"Topics Mastered: {memory.topics_mastered}\n"
            f"Topics Pending: {memory.topics_pending}\n"
            f"Detected Misconceptions: {memory.detected_misconceptions}\n"
            f"Quiz Performance: {memory.quiz_correct}/{memory.quiz_total} correct\n"
            f"Lesson Plan Progress: {plan_progress}\n\n"
            f"Recent Conversation Transcript:\n{transcript_text}\n\n"
            "Generate the session report and extract the User Persona Profile settings for this student."
        )
        
        topics_covered = memory.topics_mastered or "General discussion"
        topics_for_review = memory.detected_misconceptions or memory.topics_pending or "None detected"
        key_takeaways = "The student engaged with the tutor, but there is not enough data to form a detailed summary."
        suggested_next_steps = "Continue practicing the material and start a new session to pick up where we left off."
        recommended_persona = None
        recommended_learning_profile = None

        try:
            client = get_llm_client()
            settings = get_settings()
            
            response = await llm_resilience_service.generate_content_safe(
                client=client,
                model=settings.GEMINI_MODEL,
                contents=user_prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system_instruction,
                    temperature=0.3,
                    response_mime_type="application/json"
                )
            )
            
            response_text = response.text
            
            report_data = json.loads(response_text)
            topics_covered = report_data.get("topics_covered", topics_covered)
            topics_for_review = report_data.get("topics_for_review", topics_for_review)
            key_takeaways = report_data.get("key_takeaways", key_takeaways)
            suggested_next_steps = report_data.get("suggested_next_steps", suggested_next_steps)
            recommended_persona = report_data.get("recommended_persona", None)
            recommended_learning_profile = report_data.get("recommended_learning_profile", None)
            
        except Exception as e:
            logger.error(f"[SessionReportService] Failed to generate session report via LLM: {e}")
            logger.error(traceback.format_exc())
            
        try:
            new_report = SessionReport(
                session_id=s_uuid,
                topics_covered=topics_covered,
                topics_mastered=memory.topics_mastered,
                topics_for_review=topics_for_review,
                quiz_total=memory.quiz_total,
                quiz_correct=memory.quiz_correct,
                lesson_plan_progress=plan_progress,
                key_takeaways=key_takeaways,
                suggested_next_steps=suggested_next_steps,
                duration_minutes=session.time_consumed_minutes
            )
            db.add(new_report)
            
            if recommended_persona:
                from app.models.user_persona_profile import UserPersonaProfile
                from app.common.enums import FrustrationTolerance, AttentionSpan, MotivationLevel, FeedbackStyle, CommunicationStyle
                
                res_pers = await db.execute(select(UserPersonaProfile).filter(UserPersonaProfile.user_id == session.user_id))
                persona = res_pers.scalars().first()
                if not persona:
                    persona = UserPersonaProfile(user_id=session.user_id)
                    db.add(persona)
                
                try:
                    if recommended_persona.get("understanding_confidence") is not None:
                        persona.understanding_confidence = int(recommended_persona["understanding_confidence"])
                    if recommended_persona.get("frustration_tolerance"): persona.frustration_tolerance = FrustrationTolerance(recommended_persona["frustration_tolerance"].lower())
                    if recommended_persona.get("attention_span"): persona.attention_span = AttentionSpan(recommended_persona["attention_span"].lower())
                    if recommended_persona.get("motivation_level"): persona.motivation_level = MotivationLevel(recommended_persona["motivation_level"].lower())
                    if recommended_persona.get("preferred_feedback_style"): persona.preferred_feedback_style = FeedbackStyle(recommended_persona["preferred_feedback_style"].lower())
                    if recommended_persona.get("communication_style"): persona.communication_style = CommunicationStyle(recommended_persona["communication_style"].lower())
                    if recommended_persona.get("custom_observations"): persona.custom_observations = recommended_persona["custom_observations"]
                except Exception as enum_err:
                    logger.warning(f"Failed to map LLM persona to UserPersonaProfile: {enum_err}")

            if recommended_learning_profile:
                from app.models.user_learning_profile import UserLearningProfile
                from app.common.enums import LearningStyle, PreferredPace
                
                res_lp = await db.execute(select(UserLearningProfile).filter(UserLearningProfile.user_id == session.user_id))
                learning_profile = res_lp.scalars().first()
                if not learning_profile:
                    learning_profile = UserLearningProfile(user_id=session.user_id)
                    db.add(learning_profile)
                
                try:
                    if recommended_learning_profile.get("learning_style"): learning_profile.learning_style = LearningStyle(recommended_learning_profile["learning_style"].lower())
                    if recommended_learning_profile.get("preferred_pace"): learning_profile.preferred_pace = PreferredPace(recommended_learning_profile["preferred_pace"].lower())
                    if recommended_learning_profile.get("interests"): learning_profile.interests = recommended_learning_profile["interests"]
                    if recommended_learning_profile.get("strengths"): learning_profile.strengths = recommended_learning_profile["strengths"]
                    if recommended_learning_profile.get("weaknesses"): learning_profile.weaknesses = recommended_learning_profile["weaknesses"]
                    if recommended_learning_profile.get("goals"): learning_profile.goals = recommended_learning_profile["goals"]
                except Exception as enum_err:
                    logger.warning(f"Failed to map LLM learning profile to UserLearningProfile: {enum_err}")

            await db.commit()
            await db.refresh(new_report)
            logger.info(f"[SessionReportService] Session report generated for session {session_id}.")
            return new_report
        except Exception as e:
            logger.error(f"[SessionReportService] DB Error saving session report: {e}")
            await db.rollback()
            return None


session_report_service = SessionReportService()
