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

async def build_history_contents(db: AsyncSession | None, session_id: str, prompt: str) -> list[types.Content]:
    contents = []
    if db and session_id:
        try:
            s_uuid = uuid.UUID(session_id)
            
            # Inject Summary if it exists
            from app.models.session_memory import SessionMemory
            result_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
            mem = result_mem.scalars().first()
            if mem and getattr(mem, 'summary'):
                contents.append(
                    types.Content(
                        role="user",
                        parts=[types.Part.from_text(text=f"Session Summary Context: {mem.summary}")]
                    )
                )

            # Inject Current Board State & Hidden Undo/Redo Memory
            from app.models.active_board_item import ActiveBoardItem
            from app.models.session_board_history import SessionBoardHistory

            # 1 & 2. Fetch Board Items (Visible & Hidden in a single query)
            result_board = await db.execute(select(ActiveBoardItem).filter(
                ActiveBoardItem.session_id == s_uuid
            ).order_by(ActiveBoardItem.created_at.asc()))
            all_board_items = result_board.scalars().all()
            
            visible_items = [item for item in all_board_items if item.status == "visible"]
            hidden_items = [item for item in all_board_items if item.status == "hidden"][-3:]

            def format_board_item(item, truncate_limit: int = 180):
                content_str = str(item.content).strip()
                if item.content_type == "image":
                    m = re.search(r'/api/v1/documents/([a-f0-9\-]+)/pages/(\d+)', content_str, re.IGNORECASE)
                    if m:
                        return f"- ID:{item.id}|image|Document Page {m.group(2)} ({content_str})"
                    return f"- ID:{item.id}|image|{content_str}"
                elif item.content_type == "json_quiz":
                    try:
                        q_data = json.loads(content_str)
                        q_text = str(q_data.get("question", ""))[:80]
                        return f"- ID:{item.id}|json_quiz|Q: {q_text}"
                    except Exception:
                        return f"- ID:{item.id}|json_quiz|{content_str[:100]}"
                elif item.content_type in ["json_chart", "mermaid_diagram"] or len(content_str) > truncate_limit:
                    preview = content_str[:80].replace('\n', ' ')
                    return f"- ID:{item.id}|{item.content_type}|Preview: {preview}..."
                else:
                    return f"- ID:{item.id}|{item.content_type}|{content_str}"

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

            # Always inject board context into history so the AI never loses track of what is on the board.
            # (Truncation ensures this uses very few tokens).
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=f"<board_memory_context>\n{board_context}\n</board_memory_context>")]
                )
            )


            # Only keep last 4 turns — SessionMemory.summary covers older context
            result_transcripts = await db.execute(select(SessionTranscript).filter(
                SessionTranscript.session_id == s_uuid
            ).order_by(SessionTranscript.created_at.desc()).limit(4))
            recent_transcripts = list(reversed(result_transcripts.scalars().all()))

            for tx in recent_transcripts:
                role = "user" if str(tx.sender) == "user" else "model"
                raw_text = str(tx.text or "").strip()
                if not raw_text or is_internal_system_or_thinking_text(raw_text):
                    continue  # Ignore empty, system event prompts, or thinking traces from history
                
                text_content = sanitize_ai_text(raw_text) if role == "model" else raw_text
                if not text_content:
                    continue
                
                # Truncate AI responses in history to save tokens — summary has the full context
                if role == "model" and len(text_content) > 300:
                    text_content = text_content[:300] + "…"
                
                formatted_text = f"<student_input>{text_content}</student_input>" if role == "user" else text_content
                
                # Enforce alternating role sequence required by Gemini API
                if contents and contents[-1].role == role:
                    contents[-1].parts.append(types.Part.from_text(text=formatted_text))
                else:
                    contents.append(
                        types.Content(
                            role=role,
                            parts=[types.Part.from_text(text=formatted_text)]
                        )
                    )
        except Exception as err:
            logger.error(f"[ClassroomAgentService] Failed to fetch transcripts history: {err}")

    # Always append the current prompt (user input or system event) to the end of contents,
    # ensuring the conversation history always ends with a 'user' role as required by Gemini API.
    if prompt and str(prompt).strip():
        formatted_prompt = f"<student_input>{prompt}</student_input>" if "[SYSTEM EVENT" not in prompt else prompt
        if contents and contents[-1].role == "user":
            contents[-1].parts.append(types.Part.from_text(text=formatted_prompt))
        else:
            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=formatted_prompt)]
                )
            )
    elif len(contents) == 0:
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text="<student_input></student_input>")]
            )
        )
    return contents

