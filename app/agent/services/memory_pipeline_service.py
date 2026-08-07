from typing import Optional
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_memory import SessionMemory

class MemoryPipelineService:
    async def get_memory_context(self, db: AsyncSession | None, session_id: str) -> str:
        if not db or not session_id:
            return ""
        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
            memory = res.scalars().first()
            if memory:
                return self.build_memory_prompt(memory)
            return ""
        except Exception:
            return ""

    @staticmethod
    def build_memory_prompt(memory: Optional[SessionMemory]) -> str:
        """
        Formats session memory context into a structured string.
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

        misc_line = f"\nActive Misconceptions: {misconceptions}" if misconceptions else ""

        return (
            f"SESSION MEMORY:\n"
            f"Topics Mastered: {topics_mastered}\n"
            f"Topics Pending: {topics_pending}{misc_line}\n"
            f"Quiz Accuracy: {acc_str}\n"
            f"Progress Summary: {last_summary}"
        )

memory_pipeline_service = MemoryPipelineService()
