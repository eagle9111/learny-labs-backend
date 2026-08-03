from typing import Optional
from app.models.session_memory import SessionMemory

class MemoryPipelineService:
    @staticmethod
    def build_memory_prompt(memory: Optional[SessionMemory]) -> str:
        """
        Formats session memory context into a clean string.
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

        misc_str = f" | Detected Misconceptions Log: {misconceptions}" if misconceptions else ""

        return f"MEMORY: Mastered: {topics_mastered} | Pending: {topics_pending}{misc_str} | Quiz Accuracy: {acc_str} | Last Summary: {last_summary}"

memory_pipeline_service = MemoryPipelineService()
