import logging
import json
from uuid import UUID
from sqlalchemy.orm import Session
from app.core.llm_client import get_llm_client
from google.genai import types
from app.core.config import get_settings
from app.models.session_memory import SessionMemory

logger = logging.getLogger(__name__)

async def summarize_session_memory(session_id: UUID, db: Session, transcripts: list[dict]) -> None:
  """
  Periodically analyzes recent classroom transcripts (user + AI turns)
  and updates SessionMemory in PostgreSQL with updated topics_mastered,
  topics_pending, and progress summary.
  """
  if not transcripts or len(transcripts) < 2:
    return

  settings = get_settings()
  if not settings.GEMINI_API_KEY:
    return

  try:
    client = get_llm_client()
    
    # Format recent conversation history
    dialogue = []
    for t in transcripts[-12:]: # Last 12 messages
      role = "Student" if t.get("sender") == "user" else "Tutor"
      dialogue.append(f"{role}: {t.get('text', '')}")

    conversation_str = "\n".join(dialogue)

    prompt = f"""
    Analyze the following live tutoring session conversation between Student and Tutor.
    
    Conversation So Far:
    {conversation_str}

    Return a valid JSON object with the following fields:
    1. "topics_mastered": A concise summary of topics/concepts the student has understood or mastered so far.
    2. "topics_pending": A concise summary of topics the student is struggling with, confused about, or explicitly asked to repeat/go back to.
    3. "summary": A 1-2 sentence overall summary of current lesson progress.

    Output format MUST be strictly raw valid JSON. Do not include markdown code blocks.
    """

    response = client.models.generate_content(
      model=settings.GEMINI_MODEL,
      contents=prompt,
      config=types.GenerateContentConfig(
        response_mime_type="application/json",
        temperature=0.2
      )
    )

    if response.text:
      data = json.loads(response.text)
      topics_mastered = data.get("topics_mastered", "")
      topics_pending = data.get("topics_pending", "")
      summary_text = data.get("summary", "")

      # Save to database
      mem = db.query(SessionMemory).filter(SessionMemory.session_id == session_id).first()
      if not mem:
        mem = SessionMemory(
          session_id=session_id,
          topics_mastered=topics_mastered,
          topics_pending=topics_pending,
          summary=summary_text
        )
        db.add(mem)
      else:
        mem.topics_mastered = topics_mastered
        mem.topics_pending = topics_pending
        mem.summary = summary_text

      db.commit()
      logger.info(f"[MemorySummarizer] Updated SessionMemory for session {session_id}")

  except Exception as e:
    logger.error(f"[MemorySummarizer] Failed to summarize session memory: {e}")
