import logging
import uuid
import hashlib
import json
import re
from google.genai import types
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_transcript import SessionTranscript
from app.common.text_sanitizer import sanitize_ai_text, is_internal_system_or_thinking_text

logger = logging.getLogger(__name__)

# Per-session board state hash cache (in-process, per-worker).
# Avoids re-injecting the full board context on every turn when nothing changed.
# Format: { session_id_str: "sha256_first16chars" }
_board_hash_cache: dict[str, str] = {}


def preserve_formulas_and_truncate_older_turn(text: str, max_chars: int = 400) -> str:
    """
    Truncates conversational padding from older tutor turns while preserving
    mathematical formulas, LaTeX derivations, and equations in full.
    """
    if len(text) <= max_chars:
        return text

    # Extract all formula and equation blocks: $$...$$, $...$, \[...\], \(...\)
    formula_matches = list(re.finditer(r'(\$\$[\s\S]*?\$\$|\$[^\$\n]+?\$|\\\[[\s\S]*?\\\]|\\\([\s\S]*?\\\))', text))
    if not formula_matches:
        truncated = text[:max_chars]
        last_period = max(truncated.rfind(". "), truncated.rfind(".\n"), truncated.rfind("! "), truncated.rfind("? "))
        if last_period > max_chars // 2:
            return truncated[:last_period + 1] + " …"
        return truncated + " …"

    formulas = [m.group(0).strip() for m in formula_matches]
    unique_formulas = []
    for f in formulas:
        if f not in unique_formulas:
            unique_formulas.append(f)

    first_start = formula_matches[0].start()
    prefix = text[:first_start].strip()
    if len(prefix) > 150:
        prefix = prefix[:145] + "…"

    formulas_block = "\n".join(unique_formulas)
    result = f"{prefix}\n[Key Derivations]:\n{formulas_block}".strip()
    return result if len(result) < 1500 else result[:1500] + " …"


def format_board_item(item, truncate_limit: int = 180) -> str:
    content_str = str(item.content or "").strip()
    if item.content_type == "image":
        m = re.search(r'/api/v1/documents/([a-f0-9\-]+)/pages/(\d+)', content_str, re.IGNORECASE)
        if m:
            return f"- ID:{item.id}|image|Document Page {m.group(2)} ({content_str})"
        return f"- ID:{item.id}|image|{content_str}"
    elif item.content_type == "simulation":
        try:
            s_data = json.loads(content_str)
            s_title = s_data.get("title", "Interactive Simulation")
            s_type = s_data.get("simulation_type", "visual")
            s_desc = s_data.get("description", "")
            return f"- ID:{item.id}|simulation|Active Simulation: '{s_title}' ({s_type}) - {s_desc}"
        except Exception:
            return f"- ID:{item.id}|simulation|Active Simulation"
    elif item.content_type == "json_quiz":
        try:
            q_data = json.loads(content_str)
            q_text = str(q_data.get("question", ""))[:80]
            return f"- ID:{item.id}|json_quiz|Q: {q_text}"
        except Exception:
            return f"- ID:{item.id}|json_quiz|{content_str[:100]}"
    elif item.content_type == "mermaid_diagram":
        preview = content_str[:100].replace('\n', ' ')
        return f"- ID:{item.id}|mermaid_diagram|Diagram: {preview}..."
    elif item.content_type in ("code", "code_node"):
        try:
            c_data = json.loads(content_str)
            return f"- ID:{item.id}|code|Code: '{c_data.get('title', 'Workspace')}' ({c_data.get('language', 'code')})"
        except Exception:
            return f"- ID:{item.id}|code|Code Workspace"
    elif item.content_type == "json_table":
        try:
            t_data = json.loads(content_str)
            t_title = t_data.get("title", "Data Table")
            t_cols = ", ".join(t_data.get("headers", []))
            return f"- ID:{item.id}|json_table|Table: '{t_title}' (Columns: {t_cols})"
        except Exception:
            return f"- ID:{item.id}|json_table|Data Table"
    elif item.content_type == "json_chart":
        try:
            ch_data = json.loads(content_str)
            return f"- ID:{item.id}|json_chart|Chart: '{ch_data.get('title', 'Chart')}' ({ch_data.get('type', 'cartesian')})"
        except Exception:
            return f"- ID:{item.id}|json_chart|Chart"
    elif len(content_str) > truncate_limit:
        preview = content_str[:80].replace('\n', ' ')
        return f"- ID:{item.id}|{item.content_type}|Preview: {preview}..."
    else:
        return f"- ID:{item.id}|{item.content_type}|{content_str}"


async def build_history_contents(db: AsyncSession | None, session_id: str, prompt: str) -> list[types.Content]:
    contents = []

    def append_content(role: str, text: str):
        if contents and contents[-1].role == role:
            contents[-1].parts.append(types.Part.from_text(text=text))
        else:
            contents.append(
                types.Content(
                    role=role,
                    parts=[types.Part.from_text(text=text)]
                )
            )

    board_context = ""
    if db and session_id:
        try:
            s_uuid = uuid.UUID(session_id)
            
            # Inject Cognitive Session Memory (persistent learner profile)
            from app.models.session_memory import SessionMemory
            result_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
            mem = result_mem.scalars().first()
            if mem:
                mem_parts = []
                if getattr(mem, 'summary'):
                    mem_parts.append(f"Progress: {mem.summary}")
                if getattr(mem, 'topics_mastered') and mem.topics_mastered != "None":
                    mem_parts.append(f"Mastered: {mem.topics_mastered}")
                if getattr(mem, 'topics_pending') and mem.topics_pending != "None":
                    mem_parts.append(f"Working On: {mem.topics_pending}")
                if getattr(mem, 'detected_misconceptions') and mem.detected_misconceptions.lower() != "none":
                    mem_parts.append(f"Misconceptions to Address: {mem.detected_misconceptions}")
                if mem_parts:
                    append_content("user", f"<student_memory_context>\n" + "\n".join(mem_parts) + "\n</student_memory_context>")

            # Fetch Current Live Board Items & Hidden Undo/Redo Memory
            from app.models.active_board_item import ActiveBoardItem

            result_board = await db.execute(select(ActiveBoardItem).filter(
                ActiveBoardItem.session_id == s_uuid
            ).order_by(ActiveBoardItem.created_at.asc()))
            all_board_items = result_board.scalars().all()
            
            visible_items = [item for item in all_board_items if item.status == "visible"]
            hidden_items = [item for item in all_board_items if item.status == "hidden"][-3:]

            if visible_items:
                visible_str = "\n".join([format_board_item(item) for item in visible_items])
                visible_context = f"BOARD:\n{visible_str}"
            else:
                visible_context = "BOARD: EMPTY"

            if hidden_items:
                hidden_str = "\n".join([format_board_item(item) for item in hidden_items])
                hidden_context = f"\nHIDDEN (restorable via manage_board_grid restore):\n{hidden_str}"
            else:
                hidden_context = ""

            board_context = f"{visible_context}{hidden_context}"

            # Keep last 20 transcripts for dialogue continuity
            result_transcripts = await db.execute(select(SessionTranscript).filter(
                SessionTranscript.session_id == s_uuid
            ).order_by(SessionTranscript.created_at.desc()).limit(20))
            recent_transcripts = list(reversed(result_transcripts.scalars().all()))

            # Determine the index of the latest model turn to preserve it in full
            last_model_idx = -1
            for idx in range(len(recent_transcripts) - 1, -1, -1):
                if str(recent_transcripts[idx].sender) != "user":
                    last_model_idx = idx
                    break

            for idx, tx in enumerate(recent_transcripts):
                role = "user" if str(tx.sender) == "user" else "model"
                raw_text = str(tx.text or "").strip()
                if not raw_text or is_internal_system_or_thinking_text(raw_text):
                    continue  # Ignore empty, system event prompts, or thinking traces from history
                
                text_content = sanitize_ai_text(raw_text) if role == "model" else raw_text
                if not text_content:
                    continue

                if role == "model":
                    lower_raw = raw_text.lower()
                    if any(phrase in lower_raw for phrase in [
                        "physical safety considerations",
                        "can't create a simulation",
                        "cannot create a simulation",
                        "can't build a simulation",
                        "cannot build a simulation",
                        "can't simulate this",
                        "cannot simulate this",
                        "unable to create a simulation",
                        "unable to simulate",
                    ]):
                        continue

                    # Keep the last tutor turn in full; truncate older turns while preserving math/formulas
                    if idx != last_model_idx:
                        text_content = preserve_formulas_and_truncate_older_turn(text_content, max_chars=1600)
                else:
                    # User turn: preserve reasonable length
                    if len(text_content) > 1000:
                        text_content = text_content[:995] + " …"

                formatted_text = f"<student_input>{text_content}</student_input>" if role == "user" else text_content
                
                # Enforce alternating role sequence required by Gemini API
                append_content(role, formatted_text)
        except Exception as err:
            logger.error(f"[ClassroomAgentService] Failed to fetch transcripts history: {err}")

    # Always inject the LIVE CURRENT BOARD STATE at the CURRENT turn so the AI
    # has live, up-to-the-minute board awareness instead of relying on stale past turns.
    board_block = f"<board_memory_context>\n{board_context}\n</board_memory_context>\n" if board_context else ""
    if prompt and str(prompt).strip():
        formatted_prompt = f"<student_input>{prompt}</student_input>" if "[SYSTEM EVENT" not in prompt else prompt
        append_content("user", f"{board_block}{formatted_prompt}")
    elif len(contents) == 0:
        append_content("user", f"{board_block}<student_input></student_input>")
    elif board_block:
        append_content("user", board_block)
    return contents
