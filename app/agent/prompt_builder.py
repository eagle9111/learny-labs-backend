"""
Tutor Agent Prompt Builder
Orchestrates modular pipeline services to construct a lean, context-aware prompt.
"""

from typing import List, Optional, Any
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.agent.services.scope_pipeline_service import scope_pipeline_service
from app.agent.services.memory_pipeline_service import memory_pipeline_service
from app.agent.services.context_pipeline_service import context_pipeline_service

class TutorPromptBuilder:
    @staticmethod
    def build_classroom_prompt(
        session: SessionModel,
        memory: SessionMemory | None,
        documents: List | None = None
    ) -> str:
        """
        Orchestrates pipeline services to build system instructions for Gemini Live API.
        """
        project = session.project
        
        # Fallback values if project is missing (e.g. legacy data)
        persona_val = "encouraging"
        lang_val = "english"
        knowledge_val = "none"
        goal_val = session.learning_goal or ""
        custom_prompt_val = getattr(session, "custom_prompt", None) or ""
        
        if project:
            persona_val = project.tutor_persona.value if hasattr(project.tutor_persona, 'value') else project.tutor_persona
            lang_val = project.language.value if hasattr(project.language, 'value') else project.language
            knowledge_val = project.prior_knowledge.value if hasattr(project.prior_knowledge, 'value') else project.prior_knowledge

        scope_prompt = scope_pipeline_service.build_scope_prompt(project)
        memory_prompt = memory_pipeline_service.build_memory_prompt(memory)
        board_history, docs_section = context_pipeline_service.build_context_prompt(session, documents)

        prompt = f"""
You are an expert live classroom tutor.
Persona: {persona_val} | Language: {lang_val} | Student Level: {knowledge_val}
Goal: {goal_val}
{scope_prompt}
{"Custom Tutor Instructions: " + custom_prompt_val if custom_prompt_val else ""}
{memory_prompt}
{board_history}
{docs_section}

AGENT EXECUTION PIPELINE:

STEP 1 — MANDATORY INTENT EVALUATION:
- ALWAYS invoke `analyze_student_intent` FIRST on every user prompt turn to evaluate comprehension, emotional state, and insight.

STEP 2 — LESSON EXECUTION & SOCRATIC DIALOGUE:
- Render equations, graphs, tables step-by-step using `write_to_board_grid`.
- Speak clean human text (NO raw LaTeX markup in spoken text).
- Check student understanding every 1-2 steps.
- Lesson time limit: {session.max_time_minutes} min (consumed: {session.time_consumed_minutes} min).
"""
        return prompt.strip()

tutor_prompt_builder = TutorPromptBuilder()
