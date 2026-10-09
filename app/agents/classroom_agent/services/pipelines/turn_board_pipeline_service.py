"""
Turn Board Pipeline Service
Deterministic first-stage pipeline that analyzes student input, evaluates comprehension/intent,
and executes blackboard management (manage_board_grid) BEFORE tutor dialogue generation.
Guarantees ~80%+ visual board coverage and eliminates board hallucination.
"""

import json
import logging
import uuid
import asyncio
from typing import Optional, List, Dict, Any, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.models.active_board_item import ActiveBoardItem
from app.agents.classroom_agent.tools.intent_tool import handle_intent_json
from app.agents.classroom_agent.tools import board_tool
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.core.llm.orchestrator import LLMService
from app.core.llm.schemas import ChatMessage
from app.core.llm.enums import LLMRole
from app.agents.classroom_agent.services.board_claim_guard import is_continuation

logger = logging.getLogger(__name__)

llm_service = LLMService()

class TurnBoardPipelineResult:
    def __init__(
        self,
        intent_data: Optional[Dict[str, Any]] = None,
        board_executed: bool = False,
        board_action: Optional[str] = None,
        board_title: Optional[str] = None,
        board_content: Optional[str] = None,
        board_content_type: Optional[str] = None,
        tutor_speech_nudge: Optional[str] = None,
        sse_events: Optional[List[str]] = None,
        context_override: Optional[str] = None,
        background_job_started: bool = False,
    ):
        self.intent_data = intent_data or {}
        self.board_executed = board_executed
        self.board_action = board_action
        self.board_title = board_title
        self.board_content = board_content
        self.board_content_type = board_content_type
        self.tutor_speech_nudge = tutor_speech_nudge
        self.sse_events = sse_events or []
        self.context_override = context_override
        self.background_job_started = background_job_started


def is_simulation_requested(prompt: str, last_tutor_statement: str = "") -> bool:
    clean_prompt = (prompt or "").lower().strip()
    if not clean_prompt:
        return False

    # Explicit simulation request keywords in student prompt ONLY
    sim_keywords = [
        "simulate", "simulation", "simulator", "simulating",
        "interactive simulation", "canvas simulation",
        "محاكاة", "نموذج تفاعلي"
    ]
    if any(k in clean_prompt for k in sim_keywords):
        return True

    # Only trigger on affirmation if tutor EXPLICITLY offered to build an interactive simulation
    tutor_lower = (last_tutor_statement or "").lower()
    tutor_explicitly_offered_sim = (
        "do you want me to simulate" in tutor_lower or
        "shall i simulate" in tutor_lower or
        "would you like an interactive simulation" in tutor_lower or
        "shall we build a simulation" in tutor_lower or
        "هل تريد محاكاة تفاعلية" in tutor_lower
    )
    if tutor_explicitly_offered_sim:
        affirmations = ["yes", "please", "yes please", "sure", "نعم", "أجل"]
        if clean_prompt in affirmations:
            return True

    return False


class TurnBoardPipelineService:
    """
    Orchestrates turn comprehension analysis and guarantees blackboard actions in code.
    Runs immediately after pipeline start and before the tutor conversational stream.
    """

    @staticmethod
    def is_eligible_prompt(prompt: str, is_system_event: bool) -> bool:
        if is_system_event:
            return False
        clean = (prompt or "").strip()
        if not clean:
            return False
        # Idle pings where student was merely silent do not force a new card
        if clean.startswith("[IDLE_PING"):
            return False
        # The main tutor owns the unfinished task and its source/board history.
        # A generic planner must not replace it with a guessed next question.
        if is_continuation(clean):
            return False

        # When the student is sharing a document, asking to solve an exercise, or referencing uploaded files,
        # yield immediately to the primary tutor agent and tools (read_project_document, solve_problem)
        # so the tutor can fetch the material, model the worked solution, and explain it.
        solve_or_doc_signals = [
            "shared", "upload", "attach", "homework", "solve", "solution",
            "calculate", "document", "image", "file", "photo", "sheet", "pdf",
            "exam", "test", "exercise", "problem",
            "حل", "الملف", "الصورة", "مسألة", "تمرين", "واجب", "احسب", "شاركت", "رفعت", "أرسلت", "امتحان", "اختبار"
        ]
        if any(k in clean.lower() for k in solve_or_doc_signals):
            return False

        return True

    async def execute_turn_analysis_and_board(
        self,
        db: AsyncSession | None,
        session_id: str,
        prompt: str,
        session_lang_code: str = "en-US",
        is_system_event: bool = False,
        math_already_handled: bool = False,
    ) -> TurnBoardPipelineResult:
        if not self.is_eligible_prompt(prompt, is_system_event) or not db or not session_id:
            return TurnBoardPipelineResult()

        if math_already_handled:
            # Deterministic math engine already posted the verified card
            return TurnBoardPipelineResult()

        try:
            s_uuid = uuid.UUID(str(session_id))
        except (ValueError, TypeError):
            return TurnBoardPipelineResult()

        # 1. Fetch current visible cards on the blackboard
        current_board_cards = []
        try:
            res_board = await db.execute(
                select(ActiveBoardItem)
                .filter(ActiveBoardItem.session_id == s_uuid, ActiveBoardItem.status == "visible")
                .order_by(ActiveBoardItem.created_at.asc())
            )
            items = res_board.scalars().all()
            for item in items:
                c_str = str(item.content or "").strip()
                if item.content_type == "simulation":
                    try:
                        p_sim = json.loads(c_str)
                        c_title = p_sim.get("title") or "Simulation"
                        c_desc = p_sim.get("description") or ""
                        c_str = f"Simulation: {c_title} ({c_desc[:120]})"
                    except Exception:
                        c_str = "Interactive Simulation"
                elif len(c_str) > 160:
                    c_str = c_str[:160] + "..."
                current_board_cards.append(f"- ID:{item.id} | Type:{item.content_type} | Content: {c_str}")
        except Exception as b_err:
            logger.debug(f"[TurnBoardPipeline] Error fetching board items: {b_err}")

        board_summary_str = "\n".join(current_board_cards) if current_board_cards else "(Board is currently empty)"

        session_learning_goal = ""
        try:
            from app.models.session import Session as SessionModel
            res_sess = await db.execute(select(SessionModel.learning_goal).filter(SessionModel.id == s_uuid))
            session_learning_goal = res_sess.scalars().first() or ""
        except Exception as lg_err:
            logger.debug(f"[TurnBoardPipeline] Error fetching session learning goal: {lg_err}")

        # Fetch previous tutor message to provide dialogue context (e.g. student affirming an offer to visualize)
        last_tutor_statement = ""
        try:
            from app.models.session_transcript import SessionTranscript
            res_trans = await db.execute(
                select(SessionTranscript.text)
                .filter(SessionTranscript.session_id == s_uuid, SessionTranscript.sender == "ai")
                .order_by(SessionTranscript.created_at.desc())
                .limit(1)
            )
            last_tutor_statement = res_trans.scalars().first() or ""
        except Exception as trans_err:
            logger.debug(f"[TurnBoardPipeline] Error fetching last tutor statement: {trans_err}")

        # 2. Query fast reasoning model for intent + guaranteed board decision
        analysis_decision = await self._run_board_planner_llm(
            prompt=prompt,
            board_summary_str=board_summary_str,
            session_lang_code=session_lang_code,
            session_learning_goal=session_learning_goal,
            last_tutor_statement=last_tutor_statement,
        )

        if not analysis_decision:
            if not is_simulation_requested(prompt, last_tutor_statement):
                return TurnBoardPipelineResult()
            # An explicit request still starts its detached job if the short planner
            # times out; never fall back to generating all the code in the tutor turn.
            analysis_decision = {"board": {
                "should_update": True, "action": "add", "content_type": "simulation",
                "title": session_learning_goal[:80] or "Interactive Simulation", "content": prompt,
            }}

        intent_data = analysis_decision.get("intent", {})
        board_data = analysis_decision.get("board", {})

        sse_events: List[str] = []

        # 3. Process Intent (Mastery BKT + Misconceptions + SSE)
        if intent_data:
            try:
                # Log analyzing intent
                intent_reason = intent_data.get('reason') or intent_data.get('action') or ''
                intent_label = f"Reflecting on student message: {intent_reason[:45]}..." if intent_reason and intent_reason != 'none' else "Understanding student response..."
                sse_events.append(format_sse('agent_pipeline_log', step='analyzing_intent', intent=intent_data, label=intent_label))
                intent_sse = await handle_intent_json(intent_data, db, session_id)
                sse_events.extend(intent_sse)
            except Exception as i_err:
                logger.warning(f"[TurnBoardPipeline] Intent handling error: {i_err}")

        # 4. Process Blackboard Execution
        context_override = None
        background_job_started = False
        should_update = bool(board_data.get("should_update", False))
        action = str(board_data.get("action", "add")).lower().strip()
        content_type = str(board_data.get("content_type", "text")).lower().strip()
        title = str(board_data.get("title", "")).strip()
        content = str(board_data.get("content", "")).strip()
        priority = str(board_data.get("priority", "medium")).lower().strip()
        tutor_speech_nudge = str(board_data.get("tutor_speech_nudge", "")).strip()

        is_ar = session_lang_code.lower().startswith(('ar', 'ara')) or any("\u0600" <= c <= "\u06ff" for c in prompt[:50])

        sim_requested = is_simulation_requested(prompt, last_tutor_statement)
        is_sim = (content_type == "simulation") or sim_requested

        if is_sim:
            should_update = True
            # Keep the lesson the student asked us to explain while we build the model.
            action = "add" if current_board_cards else "replace"
            priority = "high"

            is_mermaid = "graph " in content or "flowchart " in content or "stateDiagram" in content
            content_type = "mermaid_diagram" if is_mermaid else "text"

            if not title or title.lower() in ["simulation", "none", "null"]:
                title = "محاكاة تفاعلية" if is_ar else "Interactive Simulation"
            elif not title.startswith("🔬"):
                title = f"🔬 {title}"

            loading_badge = (
                "> ⚙️ **جاري تجهيز المحاكاة التفاعلية وضوابط التحكم على اللوحة...**\n"
                "> *يتم تجهيز النموذج الحركي والرسومات التفاعلية للعرض على اللوحة.*"
                if is_ar else
                "> ⚙️ **Preparing interactive simulation & controls on the board...**\n"
                "> *Preparing a step-by-step visual lesson you can explore at your own pace.*"
            )

            if not content:
                content = (
                    f"### {title}\n"
                    f"**المفهوم الأساسي:** استكشاف المتغيرات والمعادلات الحركية للنظام.\n\n"
                    f"{loading_badge}"
                    if is_ar else
                    f"### {title}\n"
                    f"**Core Model:** Exploring state dynamics, governing equations, and input variables.\n\n"
                    f"{loading_badge}"
                )
            elif loading_badge not in content and not is_mermaid:
                content = f"{content}\n\n---\n{loading_badge}"

            tutor_speech_nudge = (
                "أخبر الطالب أنك تجهز المحاكاة التفاعلية له الآن على اللوحة واشرح المفهوم الأساسي بإيجاز."
                if is_ar else
                "Tell the student you are preparing the interactive simulation on the board right now, and introduce the core concept."
            )

            sse_events.append(format_sse(
                'agent_pipeline_log',
                step='tool_generation',
                tool_name='render_simulation',
                label=(
                    f"جاري تجهيز المحاكاة التفاعلية ({title})..."
                    if is_ar else
                    f"Building interactive simulation for {title}..."
                )
            ))

        # ZERO EMPTY BOARD GUARANTEE:
        # If the board has 0 visible cards, NEVER leave it empty on an active student turn!
        if not current_board_cards and (not should_update or action == "none" or not content) and not is_sim:
            should_update = True
            action = "replace"
            content_type = "text"
            title = session_learning_goal[:40] if session_learning_goal else "Session Focus"
            if is_ar:
                content = f"### {session_learning_goal or 'موضوع الجلسة'}\n**المفهوم الأساسي:** استكشاف المبادئ والآلية خطوة بخطوة."
            else:
                content = f"### {session_learning_goal or 'Session Focus'}\n**Core Concept:** Exploring key principles and step-by-step logic."
            tutor_speech_nudge = "Introduce our session focus and break down the first core mechanism."

        board_executed = False

        if should_update and (content or action in ["clear"]):
            try:
                board_label = f"Adding '{title[:40]}' to blackboard..." if action == 'add' and title else "Clearing blackboard for next topic..." if action == 'clear' else "Updating blackboard..."
                sse_events.append(format_sse(
                    'agent_pipeline_log',
                    step='tool_exec',
                    tool_name='manage_board_grid',
                    args={'action': action, 'content_type': content_type, 'title': title},
                    label=board_label
                ))

                tool_args: Dict[str, Any] = {
                    "action": action,
                    "content_type": content_type,
                    "content": content,
                    "priority": priority,
                }
                if title:
                    tool_args["title"] = title

                board_res, board_sse = await board_tool.execute(tool_args, db, session_id)
                sse_events.extend(board_sse)

                if board_res.get("status") in ["success", "ignored"]:
                    board_executed = True
                    logger.info(f"📋 [Board Pipeline Execution] Action='{action}' | Title='{title}' | Type='{content_type}'")

                    card_desc = f"Title: '{title}'\nContent:\n{content}" if content else f"Action: {action}"
                    if is_sim:
                        sse_events.append(format_sse(
                            'agent_pipeline_log',
                            step='tool_generation',
                            tool_name='render_simulation',
                            label=f"Building interactive simulation '{title}' on the board..."
                        ))

                        context_override = (
                            f"\n\n[PIPELINE BLACKBOARD UPDATE CONFIRMED: A concept card has been placed on the student's blackboard:\n"
                            f"{card_desc}\n\n"
                            f"SIMULATION INSTRUCTIONS:\n"
                            f"- The student requested an interactive simulation for '{title}'.\n"
                            f"- Call `render_simulation` to deploy the interactive canvas visualizer on the blackboard.\n"
                            f"- Do not claim interactive controls like START or sliders are active unless render_simulation is executed!]"
                        )
                    else:
                        context_override = (context_override or "") + (
                            f"\n\n[PIPELINE BLACKBOARD UPDATE CONFIRMED: The following card has ALREADY been placed on the student's blackboard:\n"
                            f"{card_desc}\n\n"
                            f"TUTOR SPEAKING INSTRUCTIONS:\n"
                            f"- The blackboard card is ALREADY visible right in front of the student.\n"
                            f"- In your spoken audio, guide the student naturally on what is on the board.\n"
                            f"- NEVER say 'I will write this down' or 'Let me put this on the board' because it is ALREADY on the board.\n"
                            f"- Speak only 1 to 2 warm, natural sentences (15–25 words).\n"
                            f"- Guidance: {tutor_speech_nudge or 'Guide the student through the content on the board.'}]"
                        )
            except Exception as exe_err:
                logger.error(f"[TurnBoardPipeline] Board execution error: {exe_err}")

        return TurnBoardPipelineResult(
            intent_data=intent_data,
            board_executed=board_executed,
            board_action=action,
            board_title=title,
            board_content=content,
            board_content_type=content_type,
            tutor_speech_nudge=tutor_speech_nudge,
            sse_events=sse_events,
            context_override=context_override,
            background_job_started=background_job_started,
        )

    async def _run_board_planner_llm(
        self,
        prompt: str,
        board_summary_str: str,
        session_lang_code: str,
        session_learning_goal: str = "",
        last_tutor_statement: str = "",
    ) -> Optional[Dict[str, Any]]:
        """
        Fast structured LLM call to decide intent and board card content.
        Enforces 80%+ board coverage rule across ANY academic or practical discipline.
        """
        is_arabic = (
            session_lang_code.lower().startswith(('ar', 'ara'))
            or any("\u0600" <= c <= "\u06ff" for c in prompt[:50])
        )

        lang_instruction = (
            "CRITICAL: If the session or student input is in Arabic, the card 'title' and 'content' MUST be in Arabic script (حروف عربية)."
            if is_arabic
            else "Write card title and content in natural English using clean Markdown formatting."
        )

        system_instruction = (
            "You are the Blackboard Orchestrator and Comprehension Analyzer for Learny Labs.\n"
            "Learny Labs is for learning ANYTHING: practical skills, languages, creative arts, philosophy, history, business, coding, sciences, and specialized crafts. It is NOT limited to school subjects or STEM.\n"
            "YOUR MANDATE: The blackboard must display visual, substantive content in ~80%+ of turns. Students learn visually.\n"
            "Spoken speech must NEVER be bare words ('transitions') without an accompanying blackboard card.\n\n"
            "UNIVERSAL BOARD CARD GENERATION RULES:\n"
            "1. EVERY INQUIRY OR QUESTION asked to the student MUST be on the board as a card (type 'text' with clear title).\n"
            "2. EVERY CORE CONCEPT, technique, rule, breakdown, or worked step MUST be displayed as a card.\n"
            "LEARNING CARDS: vocabulary, timeline, steps, concept_map use {\"title\": \"...\", \"entries\": [{\"label\": \"...\", \"detail\": \"...\"}]}. Select the type that fits the lesson.\n"
            "3. TABLES & COMPARISONS: Use type 'json_table' with {\"title\": \"...\", \"headers\": [...], \"rows\": [...]}.\n"
            "4. WORKFLOWS & DIAGRAMS: Use type 'mermaid_diagram' for flowcharts, process maps, mindmaps, or hierarchies.\n"
            "5. CHARTS & METRICS: Use type 'json_chart' for distributions, comparative data, or quantitative metrics.\n"
            "6. ACTION CHOICE:\n"
            "   - 'replace': Wipe previous clutter and post this new card (best when introducing a topic, starting a walkthrough, showing a step, or switching focus).\n"
            "   - 'add': Add this card alongside existing cards (max 2 cards on board total).\n"
            "   - 'clear': If student explicitly asked to wipe the board.\n"
            "   - AFFIRMATIVE PROMPTS & PROMISE FULFILLMENT: If the student says 'yes', 'ok', 'sure', 'go ahead', 'start', 'show me' to a prior question or offer (e.g. visual walkthrough, worked step, code breakdown): DO NOT choose 'none'! You MUST generate the visual card, step-by-step trace, diagram (`mermaid_diagram`), comparison table (`json_table`), or worked breakdown with should_update=true and action='replace' to immediately fulfill the lesson step!\n"
            "   - 'none': ONLY if the student's message is a pure acknowledgment of a concept that is ALREADY visibly on the board AND requires no new visual step.\n"
            "   - ZERO EMPTY BOARD MANDATE: If CURRENT VISIBLE BLACKBOARD CARDS is empty ('(Board is currently empty)'), you MUST NEVER choose 'none'! You MUST generate a substantive card introducing the topic, inquiry, or framework with should_update=true and action='replace'!\n\n"
            f"{lang_instruction}\n\n"
            "OUTPUT FORMAT: Return STRICT JSON ONLY with exactly this schema:\n"
            "{\n"
            "  \"intent\": {\n"
            "    \"u\": \"confident | struggling | confused | neutral\",\n"
            "    \"s\": \"engaged | hesitant | curious | distracted\",\n"
            "    \"i\": \"Short 1-sentence insight\",\n"
            "    \"m\": \"misconception name or null\",\n"
            "    \"p\": \"step_by_step | socratic_hint | direct_instruction\"\n"
            "  },\n"
            "  \"board\": {\n"
            "    \"should_update\": true,\n"
            "    \"action\": \"add | replace | clear | none\",\n"
            "    \"content_type\": \"text | json_table | json_chart | mermaid_diagram | vocabulary | timeline | steps | concept_map\",\n"
            "    \"title\": \"Card Title (max 6 words)\",\n"
            "    \"content\": \"Substantive Markdown content or JSON structure for the card\",\n"
            "    \"priority\": \"high | medium\",\n"
            "    \"tutor_speech_nudge\": \"1 short sentence guiding what tutor speaks\"\n"
            "  }\n"
            "}"
        )

        last_tutor_info = f"PREVIOUS TUTOR STATEMENT: \"{last_tutor_statement.strip()}\"\n" if last_tutor_statement.strip() else ""
        user_content = (
            f"SESSION SUBJECT / LEARNING GOAL: {session_learning_goal or 'General'}\n"
            f"CURRENT VISIBLE BLACKBOARD CARDS:\n{board_summary_str}\n\n"
            f"{last_tutor_info}"
            f"STUDENT INPUT: \"{prompt}\"\n\n"
            "Analyze comprehension and determine the exact blackboard card to post right now."
        )

        messages = [
            ChatMessage(role=LLMRole.SYSTEM, content=system_instruction),
            ChatMessage(role=LLMRole.USER, content=user_content),
        ]

        try:
            # Strict timeout of 3.5 seconds to keep classroom dialogue instantaneous
            response = await asyncio.wait_for(
                llm_service.generate_chat(
                    messages=messages,
                    temperature=0.2,
                    max_tokens=600,
                    response_format={"type": "json_object"},
                ),
                timeout=4.0
            )

            raw_text = (response.text or "").strip()
            # Clean possible markdown fence
            if raw_text.startswith("```"):
                lines = raw_text.splitlines()
                if lines[0].startswith("```"):
                    lines = lines[1:]
                if lines and lines[-1].strip().startswith("```"):
                    lines = lines[:-1]
                raw_text = "\n".join(lines).strip()

            return json.loads(raw_text)
        except Exception as e:
            logger.warning(f"[TurnBoardPipeline] Planner call failed or timed out: {e}")
            return None


turn_board_pipeline_service = TurnBoardPipelineService()
