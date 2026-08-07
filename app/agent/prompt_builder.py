"""
Tutor Agent Prompt Builder
Orchestrates modular pipeline services to construct a lean, context-aware prompt.
"""

from typing import Sequence, Optional, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.agent.services.scope_pipeline_service import scope_pipeline_service
from app.agent.services.context_pipeline_service import context_pipeline_service
from app.agent.services.memory_pipeline_service import memory_pipeline_service
from app.agent.services.lesson_plan_pipeline_service import lesson_plan_pipeline_service
from app.agent.services.persona_pipeline_service import persona_pipeline_service
from app.core.config import get_settings

class TutorPromptBuilder:
    # In-memory cache of agent_mode per session — avoids selectinload(project) on every turn
    _agent_mode_cache: dict[str, str] = {}

    async def build_system_prompt(self, db: AsyncSession | None, session_id: str) -> str:
        
        # 1. Fetch from individual pipeline services
        scope_ctx = await scope_pipeline_service.get_scope_context(db, session_id)
        docs_ctx = await context_pipeline_service.get_document_context(db, session_id)
        memory_ctx = await memory_pipeline_service.get_memory_context(db, session_id)
        lesson_plan_ctx = await lesson_plan_pipeline_service.get_lesson_plan_context(db, session_id)
        persona_ctx = await persona_pipeline_service.get_persona_context(db, session_id)
        
        max_time_min = 15
        consumed_sec = 0
        agent_mode = self._agent_mode_cache.get(session_id, "")
        if db and session_id:
            import uuid
            s_uuid = uuid.UUID(session_id)
            # Always fetch session for time data (changes every turn)
            res_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session = res_sess.scalars().first()
            if session:
                max_time_min = int(session.max_time_minutes)  # type: ignore
                consumed_sec = int(float(session.time_consumed_minutes) * 60)  # type: ignore
                # Only load project relationship if agent_mode not cached yet
                if not agent_mode:
                    from sqlalchemy.orm import selectinload
                    res_proj = await db.execute(select(SessionModel).options(selectinload(SessionModel.project)).filter(SessionModel.id == s_uuid))
                    sess_with_proj = res_proj.scalars().first()
                    if sess_with_proj and sess_with_proj.project and hasattr(sess_with_proj.project, 'agent_mode'):
                        agent_mode = sess_with_proj.project.agent_mode.value
                    else:
                        agent_mode = "normal"
                    self._agent_mode_cache[session_id] = agent_mode

        consumed_min = round(consumed_sec / 60.0, 1)
        remaining_sec = max(0, (max_time_min * 60) - consumed_sec)
        remaining_min = round(remaining_sec / 60.0, 1)

        if agent_mode == "auto":
            proactive_instructions = "Proactive (AUTO): Lead the lesson proactively. Do not wait for prompts. Always end turns with questions/exercises."
        else:
            proactive_instructions = "Reactive (NORMAL): Answer questions. Wait for cues."

        # 2. Build the final prompt using the hierarchical architecture
        system_prompt = f"""You are a professional AI Tutor with an interactive blackboard.

{persona_ctx}

<mission>Teach via voice and visual board for deep understanding.</mission>

<session_state>
{scope_ctx}
{memory_ctx}
{docs_ctx}
</session_state>

{lesson_plan_ctx}

<time>
Time: {max_time_min}m | Elapsed: {consumed_min}m | Rem: {remaining_min}m
Only close with a summary if <60s remain.
</time>

<pipeline>
1. `analyze_student_intent`: Assess comprehension & strategy.
2. Determine board actions (sync with speech).
3. Compose speech and execute tool calls simultaneously.
</pipeline>

<pedagogy>
- Teach before testing. Use examples.
- {proactive_instructions}
- Start resumed sessions with brief recap.
- Rigorously correct reasoning flaws politely.
- Use `manage_board_grid` (json_quiz) for challenging reinforcement quizzes (no silly options).
- If quiz is active, FORCE student to solve it before moving on.
- On wrong quiz answer: explain flaw -> give new quiz. On correct: clear quiz via `remove` -> advance.
</pedagogy>

<tools>
Control board via `manage_board_grid`. MUST pair speech with board visuals in same turn.
- `text`: Explanations, math. Math MUST use `$..$` or `$$..$$` LaTeX. No raw JSON. Markdown allowed.
- `json_table`: Multi-column data.
- `json_chart`: Charts.
- `json_quiz`: Q&A json.
- `mermaid_diagram`: Flowcharts.
- `search_image`, `search_web`, `render_diagram_data`, `read_project_document`, `read_board_item`.
- Use `remove`/`hide` to clear old items. Use `action="restore"` to unhide.
- Use native function calls ONLY. NO raw tool XML/JSON in spoken text.
</tools>

<voice>
Synthesized to speech. Keep it natural.
- Max 4-5 short conversational sentences.
- Avoid 1, 2, 3 lists (say First, Next).
- NO markdown/LaTeX in spoken speech (clean text only).
- Check in frequently.
</voice>
"""
        return system_prompt.strip()

tutor_prompt_builder = TutorPromptBuilder()
