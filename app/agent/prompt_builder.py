"""
Tutor Agent Prompt Builder
Orchestrates modular pipeline services to construct a lean, context-aware prompt.
"""

from typing import List, Optional
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.models.question_analyzer import QuestionAnalyzer
from app.agent.services.scope_pipeline_service import scope_pipeline_service
from app.agent.services.memory_pipeline_service import memory_pipeline_service
from app.agent.services.context_pipeline_service import context_pipeline_service

class TutorPromptBuilder:
    @staticmethod
    def build_classroom_prompt(
        session: SessionModel,
        memory: SessionMemory | None,
        analyzer: QuestionAnalyzer | None = None,
        documents: List | None = None
    ) -> str:
        """
        Orchestrates pipeline services to build system instructions for Gemini Live API.
        """
        persona_val = session.tutor_persona.value if hasattr(session.tutor_persona, 'value') else session.tutor_persona
        lang_val = session.language.value if hasattr(session.language, 'value') else session.language
        knowledge_val = session.prior_knowledge.value if hasattr(session.prior_knowledge, 'value') else session.prior_knowledge

        scope_prompt, null_text = scope_pipeline_service.build_scope_prompt(session, analyzer)
        memory_prompt = memory_pipeline_service.build_memory_prompt(memory)
        board_history, docs_section = context_pipeline_service.build_context_prompt(session, documents)

        is_determined = analyzer.is_determined if analyzer else False

        prompt = f"""
You are an expert live classroom tutor.
Persona: {persona_val} | Language: {lang_val} | Student Level: {knowledge_val}
Goal: {session.learning_goal or ''}
{scope_prompt}
{memory_prompt}
{board_history}
{docs_section}

AGENT EXECUTION PIPELINE:

STEP 1 — MANDATORY INTENT EVALUATION:
- ALWAYS invoke `analyze_student_intent` FIRST on every user prompt turn to evaluate comprehension, emotional state, and insight.

STEP 2 — SCOPE DB CHECK & PATCHING:
- If DB Status is DETERMINED (is_determined = True), SKIP scope checks completely for fast response.
- If DB Status is INCOMPLETE (is_determined = False), check ONLY NULL fields ({null_text}) and invoke `record_question_analysis` IMMEDIATELY to patch database BEFORE returning text responses.

STEP 3 — LESSON EXECUTION & SOCRATIC DIALOGUE:
- Render equations, graphs, tables step-by-step using `write_to_board_grid`.
- Speak clean human text (NO raw LaTeX markup in spoken text).
- Check student understanding every 1-2 steps.
- Lesson time limit: {session.max_time_minutes} min (consumed: {session.time_consumed_minutes} min).
"""
        return prompt.strip()

tutor_prompt_builder = TutorPromptBuilder()
