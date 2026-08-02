import logging
import uuid
from google.genai import types
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session_transcript import SessionTranscript

logger = logging.getLogger(__name__)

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
            hidden_items = [item for item in all_board_items if item.status == "hidden"][-5:]

            if visible_items:
                visible_str = "\n".join([
                    f"- Item ID: {item.id} | Type: {item.content_type} | Content: {item.content}"
                    for item in visible_items
                ])
                visible_context = f"CURRENT VISIBLE BOARD (Visible to student screen):\n{visible_str}"
            else:
                visible_context = "CURRENT VISIBLE BOARD: The board is currently EMPTY."

            if hidden_items:
                hidden_str = "\n".join([
                    f"- Item ID: {item.id} | Type: {item.content_type} | Content: {item.content}"
                    for item in hidden_items
                ])
                hidden_context = (
                    f"\n\nHIDDEN/CLEARED BOARD ITEMS (In Undo Memory - Currently hidden from student):\n{hidden_str}\n"
                    f"\nIMPORTANT BOARD RESTORATION INSTRUCTIONS:\n"
                    f"If the student asks to bring back, undo, or re-see a previously drawn or cleared item (e.g. 'yo give that back', 'undo', 'bring back that diagram'), "
                    f"you MUST invoke `manage_board_grid` with action='restore' and the corresponding item_id. This will unhide and restore it to the student's screen instantly!"
                )
            else:
                hidden_context = ""

            board_context = f"{visible_context}{hidden_context}"

            contents.append(
                types.Content(
                    role="user",
                    parts=[types.Part.from_text(text=f"<board_memory_context>\n{board_context}\n</board_memory_context>")]
                )
            )


            # Fetch transcripts and only keep the last 10 to save tokens
            result_transcripts = await db.execute(select(SessionTranscript).filter(
                SessionTranscript.session_id == s_uuid
            ).order_by(SessionTranscript.created_at.asc()))
            transcripts = result_transcripts.scalars().all()
            
            recent_transcripts = transcripts[-10:] if len(transcripts) > 10 else transcripts

            for tx in recent_transcripts:
                role = "user" if str(tx.sender) == "user" else "model"
                text_content = str(tx.text or "").strip()
                if not text_content or "[SYSTEM EVENT" in text_content:
                    continue  # Ignore empty or system event prompts from history
                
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

