from typing import Optional
from app.models.session_memory import SessionMemory

class MemoryPipelineService:
    @staticmethod
    def build_memory_prompt(memory: Optional[SessionMemory]) -> str:
        """
        Formats session memory context into a clean string.
        """
        topics_mastered = memory.topics_mastered if (memory and memory.topics_mastered) else ""
        topics_pending = memory.topics_pending if (memory and memory.topics_pending) else ""
        last_summary = memory.summary if (memory and memory.summary) else ""

        return f"MEMORY: Mastered: {topics_mastered} | Pending: {topics_pending} | Last Summary: {last_summary}"

memory_pipeline_service = MemoryPipelineService()
