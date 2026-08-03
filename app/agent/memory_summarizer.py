import logging
import json
from uuid import UUID
from app.db.connection import SessionLocal as AsyncSessionLocal
from app.core.llm_client import get_llm_client
from google.genai import types
from sqlalchemy.future import select
from app.core.config import get_settings
from app.models.session_memory import SessionMemory

logger = logging.getLogger(__name__)

async def summarize_session_memory(session_id: UUID, transcripts: list[dict]) -> None:
  """
  Periodically analyzes recent classroom transcripts (user + AI turns)
  and updates SessionMemory in PostgreSQL with updated topics_mastered,
  topics_pending, and progress summary.
  Runs in the background, so it creates its own DB session.
  """
  if not transcripts or len(transcripts) < 2:
    return

  settings = get_settings()
  if not settings.GEMINI_API_KEY:
    return

  try:
    async with AsyncSessionLocal() as db:
      client = get_llm_client()
      
      # Fetch existing memory to merge
      result_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == session_id))
      mem = result_mem.scalars().first()
      prev_summary = str(mem.summary) if mem and getattr(mem, 'summary') else "No previous summary."
      
      # Format recent conversation history (last 10)
      dialogue = []
      for t in transcripts[-10:]:
        role = "Student" if t.get("sender") == "user" else "Tutor"
        dialogue.append(f"{role}: {t.get('text', '')}")

      conversation_str = "\n".join(dialogue)
      prev_misconceptions = str(mem.detected_misconceptions) if mem and getattr(mem, 'detected_misconceptions', '') else "None."

      prompt = f"""
      Analyze the following live tutoring session.
      
      Previous Session Summary:
      {prev_summary}
      
      Previously Logged Misconceptions:
      {prev_misconceptions}

      Recent Conversation (Last 10 messages):
      {conversation_str}

      Merge the Previous Session Summary with the Recent Conversation and return a valid JSON object with the following fields:
      1. "topics_mastered": A concise summary of topics/concepts the student has understood or mastered overall.
      2. "topics_pending": A concise summary of topics the student is struggling with, confused about, or explicitly asked to repeat/go back to.
      3. "unresolved_misconceptions": A concise summary of lingering misconceptions the student STILL displays or has not yet fully mastered.
      4. "summary": A 1-2 sentence overall summary of the lesson progress combining the previous summary and recent conversation.

      Output format MUST be strictly raw valid JSON. Do not include markdown code blocks.
      """

      from app.services.agent.llm_resilience_service import llm_resilience_service

      try:
        response = await llm_resilience_service.generate_content_safe(
          client=client,
          model=settings.GEMINI_MODEL,
          contents=prompt,
          config=types.GenerateContentConfig(
            response_mime_type="application/json",
            temperature=0.2
          )
        )
      except Exception as e:
        logger.error(f"[MemorySummarizer] LLM error: {e}")
        return

      if response.text:
        data = json.loads(response.text)
        topics_mastered = data.get("topics_mastered", "")
        topics_pending = data.get("topics_pending", "")
        unresolved_misc = data.get("unresolved_misconceptions", "")
        summary_text = data.get("summary", "")

        # Save to database
        if not mem:
          mem = SessionMemory(
            session_id=session_id,
            topics_mastered=topics_mastered,
            topics_pending=topics_pending,
            detected_misconceptions=unresolved_misc,
            summary=summary_text
          )
          db.add(mem)
        else:
          mem.topics_mastered = topics_mastered
          mem.topics_pending = topics_pending
          if unresolved_misc and unresolved_misc.lower() != "none":
            mem.detected_misconceptions = unresolved_misc
          mem.summary = summary_text

        await db.commit()
        logger.info(f"[MemorySummarizer] Updated SessionMemory for session {session_id}")

  except Exception as e:
    logger.error(f"[MemorySummarizer] Failed to summarize session memory: {e}")
