from typing import Optional, Any
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_memory import SessionMemory
from app.models.session import Session as SessionModel
from app.shared.services.mastery_engine_service import mastery_engine_service

class MemoryPipelineService:
    async def get_memory_context(self, db: AsyncSession | None, session_id: str) -> str:
        if not db or not session_id:
            return ""
        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
            memory = res.scalars().first()

            due_reviews = []
            active_misconceptions = []

            # Retrieve user_id to query learner cognitive model
            sess_res = await db.execute(select(SessionModel.user_id).filter(SessionModel.id == s_uuid))
            user_id = sess_res.scalars().first()
            if user_id:
                try:
                    due_reviews = await mastery_engine_service.get_due_spaced_reviews(db, user_id, limit=3)
                    active_misconceptions = await mastery_engine_service.get_active_misconceptions(db, user_id)
                except Exception:
                    pass

            return self.build_memory_prompt(
                memory,
                due_reviews=due_reviews,
                relational_misconceptions=active_misconceptions
            )
        except Exception:
            return ""

    @staticmethod
    def build_memory_prompt(
        memory: Optional[SessionMemory],
        due_reviews: list[dict[str, Any]] | None = None,
        relational_misconceptions: list[dict[str, Any]] | None = None
    ) -> str:
        """
        Formats session memory context and cognitive learner model into a structured string.
        """
        topics_mastered = memory.topics_mastered if (memory and memory.topics_mastered) else "None"
        topics_pending = memory.topics_pending if (memory and memory.topics_pending) else "None"
        last_summary = memory.summary if (memory and memory.summary) else ""
        misconceptions = getattr(memory, 'detected_misconceptions', '') if memory else ''
        quiz_total = getattr(memory, 'quiz_total', 0) or 0
        quiz_correct = getattr(memory, 'quiz_correct', 0) or 0

        acc_str = "No quizzes taken yet"
        if quiz_total > 0:
            pct = round((quiz_correct / quiz_total) * 100)
            acc_str = f"{pct}% ({quiz_correct}/{quiz_total} correct)"

        lines = [
            "SESSION MEMORY:",
            f"Topics Mastered: {topics_mastered}",
            f"Topics Pending: {topics_pending}"
        ]

        if misconceptions:
            lines.append(f"Active Misconceptions: {misconceptions}")

        # Integrate structured relational misconceptions if present
        if relational_misconceptions:
            misc_items = [
                f"- {m['name']}: {m.get('description') or m.get('context_observed') or ''} (Observed {m.get('occurrence_count', 1)}x)"
                for m in relational_misconceptions[:3]
            ]
            lines.append("PERSISTENT STUDENT MISCONCEPTIONS:\n" + "\n".join(misc_items))

        # Integrate Spaced Repetition Due Concepts
        if due_reviews:
            review_items = [
                f"- {r['concept_name']} (BKT Mastery: {round(r['p_mastery'] * 100)}%, Streak: {r['streak']})"
                for r in due_reviews
            ]
            lines.append("SPACED REPETITION WARMUP DUE (Rehearse if session start allows):\n" + "\n".join(review_items))

        lines.append(f"Quiz Accuracy: {acc_str}")
        lines.append(f"Progress Summary: {last_summary}")

        return "\n".join(lines)

memory_pipeline_service = MemoryPipelineService()
