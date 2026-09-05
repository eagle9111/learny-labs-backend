import logging
import uuid
from typing import List, Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.session_transcript import SessionTranscript
from app.models.session_memory import SessionMemory
from app.models.session_lesson_plan import SessionLessonPlan
from app.models.project_document import ProjectDocument
from app.models.quiz import ProjectQuiz
from app.models.user_learning_profile import UserLearningProfile
from app.shared.tools.document_tool import _extract_single_doc

logger = logging.getLogger(__name__)


class QuizContextService:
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
        language_str = project.language.value if hasattr(project.language, "value") else str(project.language)
        prior_str = project.prior_knowledge.value if hasattr(project.prior_knowledge, "value") else str(project.prior_knowledge)
        context_parts.append(
            f"PROJECT OVERVIEW:\n"
            f"- Subject: {project.subject or project.name}\n"
            f"- Curriculum: {project.curriculum or 'Standard'}\n"
            f"- Grade Level: {project.grade_level or 'Not specified'}\n"
            f"- Language: {language_str}\n"
            f"- Prior Knowledge: {prior_str}"
        )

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

        # 5. Document Context (if provided - strictly ephemeral for MCQ quizzes)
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
                            logger.info(f"[QuizContextService] Successfully extracted {len(extracted)} chars from {d.filename} for DeepSeek grounding context")
                            doc_sections.append(f"--- SOURCE DOCUMENT: {d.filename} ---\n{extracted.strip()}")
                        else:
                            logger.warning(f"[QuizContextService] Extracted empty content for {d.filename}")
                            doc_sections.append(f"--- SOURCE DOCUMENT: {d.filename} ---")
                    except Exception as doc_err:
                        logger.warning(f"[QuizContextService] Could not extract text for {d.filename}: {doc_err}")
                        doc_sections.append(f"--- SOURCE DOCUMENT: {d.filename} ---")

                    # Ephemeral MCQ upload cleanup: delete file from Cloudflare R2 and database so it is not persisted in project files
                    try:
                        if d.file_path:
                            from app.shared.services.cloudflare_service import delete_file_from_r2
                            await delete_file_from_r2(str(d.file_path))
                        await db.delete(d)
                        await db.commit()
                        logger.info(f"[QuizContextService] Cleaned up ephemeral MCQ document {d.id} ({d.filename})")
                    except Exception as clean_err:
                        logger.warning(f"[QuizContextService] Could not clean up ephemeral doc {d.id}: {clean_err}")

                if doc_sections:
                    context_parts.append("\nATTACHED SOURCE MATERIALS & DOCUMENTS:\n" + "\n\n".join(doc_sections))

        return "\n\n".join(context_parts)
