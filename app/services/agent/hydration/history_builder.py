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

            # Fetch transcripts and only keep the last 10 to save tokens
            result_transcripts = await db.execute(select(SessionTranscript).filter(
                SessionTranscript.session_id == s_uuid
            ).order_by(SessionTranscript.created_at.asc()))
            transcripts = result_transcripts.scalars().all()
            
            recent_transcripts = transcripts[-10:] if len(transcripts) > 10 else transcripts

            for tx in recent_transcripts:
                role = "user" if str(tx.sender) == "user" else "model"
                text_content = str(tx.text)
                if role == "user":
                    text_content = f"<student_input>{text_content}</student_input>"
                contents.append(
                    types.Content(
                        role=role,
                        parts=[types.Part.from_text(text=text_content)]
                    )
                )
        except Exception as err:
            logger.error(f"[ClassroomAgentService] Failed to fetch transcripts history: {err}")

    # If no history or history fetch failed, start with the user prompt
    if len(contents) == 0:
        contents.append(
            types.Content(
                role="user",
                parts=[types.Part.from_text(text=f"<student_input>{prompt}</student_input>")]
            )
        )
    return contents
