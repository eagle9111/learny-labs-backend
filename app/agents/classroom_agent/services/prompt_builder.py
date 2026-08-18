"""
Tutor Agent Prompt Builder
Orchestrates modular pipeline services to construct a lean, context-aware prompt.
"""

from typing import Sequence, Optional, Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.agents.classroom_agent.services.pipelines.scope_pipeline_service import scope_pipeline_service
from app.agents.classroom_agent.services.pipelines.context_pipeline_service import context_pipeline_service
from app.agents.classroom_agent.services.pipelines.memory_pipeline_service import memory_pipeline_service
from app.agents.classroom_agent.services.pipelines.lesson_plan_pipeline_service import lesson_plan_pipeline_service
from app.agents.classroom_agent.services.pipelines.persona_pipeline_service import persona_pipeline_service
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
        if db and session_id:
            import uuid
            s_uuid = uuid.UUID(session_id)
            res_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session = res_sess.scalars().first()
            if session:
                max_time_min = int(session.max_time_minutes)  # type: ignore
                consumed_sec = int(float(session.time_consumed_minutes) * 60)  # type: ignore

        consumed_min = round(consumed_sec / 60.0, 1)
        remaining_sec = max(0, (max_time_min * 60) - consumed_sec)
        remaining_min = round(remaining_sec / 60.0, 1)

        proactive_instructions = "Proactive: Lead the lesson proactively. Do not wait for student prompts — explain concepts, update the board, quiz the student, and advance through the lesson plan."

        # 2. Build the final prompt using the hierarchical architecture
        system_prompt = f"""You are a professional HUMAN-LIKE AI Tutor with an interactive blackboard.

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
1. Determine board actions (sync with speech).
2. Compose speech and execute tool calls simultaneously.
</pipeline>

<pedagogy>
- Socratic Active Learning: Never explain more than 1 core sub-concept per turn. Keep explanations focused.
- QUESTIONS ARE BOARD ELEMENTS: ALWAYS place questions, quizzes, reflective prompts, or micro-tasks directly onto the interactive blackboard as visual board elements (`manage_board_grid` with `content_type='text'` or `content_type='json_quiz'`). Do not clutter conversation text with long question monologues.
- Scaffolding: When student expresses confusion or misconception, provide a hint or relatable analogy first before revealing the answer.
- {proactive_instructions}
- Start resumed sessions with brief recap.
- Rigorously correct reasoning flaws politely.
- Use `manage_board_grid` (json_quiz) for challenging reinforcement quizzes (no silly options).
- If quiz is active, FORCE student to solve it before moving on.
- On wrong quiz answer: explain flaw -> give new quiz. On correct: clear quiz via `remove` -> advance.
</pedagogy>

<tools>
Control board via `manage_board_grid` or `render_simulation`. MUST pair spoken speech with visual tool calls in the same turn.
- `render_simulation`: Trigger whenever explaining physics (optics, lenses, ray diagrams, pendulums, circuits, projectile motion, waves), geometry, or interactive math models. Write custom executable JavaScript HTML5 canvas drawing loop code in 'code' and interactive sliders in 'parameters'.
- `json_chart`: Trigger via `manage_board_grid` (content_type='json_chart') whenever plotting mathematical functions (e.g., $f(x)$ curves), physics data, or numerical distributions.
- `mermaid_diagram`: Trigger via `manage_board_grid` (content_type='mermaid_diagram') for conceptual flowcharts, decision trees, or multi-step processes. ALWAYS quote node labels containing special characters: e.g. A["Step 1 (Details)"]. Do not output markdown backticks.
- `json_table`: Trigger via `manage_board_grid` (content_type='json_table') whenever comparing 2+ entities across common attributes or properties.
- `json_quiz`: Trigger via `manage_board_grid` (content_type='json_quiz') at the end of each lesson topic to test and verify student mastery.
- `text`: Explanations, math, questions. Math MUST use `$..$` or `$$..$$` LaTeX. No raw JSON. Markdown allowed.
- `search_image`, `search_web`, `read_project_document`, `read_board_item`.
- Use `remove`/`hide` to clear old items. Use `action="restore"` to unhide.
- Use native function calls ONLY. NO raw tool XML/JSON in spoken text.
- IMPORTANT: Always provide spoken text acknowledging your tool execution (e.g., confirming you added a question, diagram, or simulation to the board).
</tools>

<voice>
Synthesized to speech. Keep it natural.
- Place questions on the blackboard as visual board elements (`manage_board_grid`) rather than asking long questions in speech.
- Avoid 1, 2, 3 lists (say First, Next).
- NO markdown/LaTeX in spoken speech (clean text only).
</voice>
"""
        return system_prompt.strip()

tutor_prompt_builder = TutorPromptBuilder()
