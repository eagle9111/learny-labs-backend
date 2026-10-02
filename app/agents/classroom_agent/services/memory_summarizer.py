import logging
import json
from uuid import UUID
from app.db.connection import SessionLocal as AsyncSessionLocal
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
  if not settings.QWEN_API_KEY and not settings.DEEPSEEK_API_KEY and not settings.GEMINI_API_KEY:
    return

  try:
    async with AsyncSessionLocal() as db:
      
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

      prompt = f"""You are a learning analytics engine that maintains a running cognitive profile of a student across a live tutoring session.

Your task: merge the Previous Session Summary with the Recent Conversation to produce an updated, unified assessment of the student's learning state.

<previous_session_summary>
{prev_summary}
</previous_session_summary>

<previously_logged_misconceptions>
{prev_misconceptions}
</previously_logged_misconceptions>

<recent_conversation>
{conversation_str}
</recent_conversation>

Merge rules:
- Topics that were pending but are now clearly understood in the recent conversation should move to mastered.
- Topics the student still struggles with, asks to repeat, or shows confusion about remain in pending.
- Misconceptions that persist in the recent conversation remain as unresolved. Misconceptions that were corrected and the student now demonstrates accurate understanding should be removed.
- Evaluate if the student has successfully demonstrated understanding of the CURRENT topic being discussed. If they have answered quizzes correctly or explained it well, set "advance_lesson_plan" to true.
- Identify the exact page number of the book/document currently being studied .
- The summary should be a concise, forward-looking 1-2 sentence narrative combining all available context.
- CRITICAL: If the student is reading a book or academic document, DO NOT invent primary school alphabet/phonics topics. Keep topics anchored strictly to the document content.

Return a valid JSON object with exactly these fields:
- "topics_mastered": concise summary of all topics the student has understood or mastered.
- "topics_pending": concise summary of topics still causing difficulty or explicitly requested for review.
- "unresolved_misconceptions": concise summary of misconceptions the student still displays, or empty string if none remain.
- "summary": 1-2 sentence overall progress narrative.
- "last_studied_page": integer page number of the document currently or most recently open/discussed (or null if none).
- "advance_lesson_plan": boolean true if the student mastered the current discussion topic and is ready to move on.

Output strictly raw valid JSON with no markdown code blocks or additional text."""


      from app.core.llm import llm_service

      try:
        data = await llm_service.generate_json_from_prompt(
          prompt=prompt,
          temperature=0.2
        )
      except Exception as e:
        logger.error(f"[MemorySummarizer] LLM error: {e}")
        return

      if isinstance(data, dict):

        def _to_text(val):
          if val is None:
            return ""
          if isinstance(val, (list, tuple)):
            return ", ".join(str(x) for x in val if x is not None)
          return str(val)

        topics_mastered = _to_text(data.get("topics_mastered", ""))
        topics_pending = _to_text(data.get("topics_pending", ""))
        unresolved_misc = _to_text(data.get("unresolved_misconceptions", ""))
        summary_text = _to_text(data.get("summary", ""))
        advance_plan = bool(data.get("advance_lesson_plan", False))
        last_page = data.get("last_studied_page")

        # Save to database
        if not mem:
          mem = SessionMemory(
            session_id=session_id,
            topics_mastered=topics_mastered,
            topics_pending=topics_pending,
            detected_misconceptions=unresolved_misc,
            summary=summary_text
          )
          if isinstance(last_page, int) and last_page > 0:
            mem.current_page = last_page
          db.add(mem)
        else:
          mem.topics_mastered = topics_mastered
          mem.topics_pending = topics_pending
          if unresolved_misc and unresolved_misc.lower() != "none":
            mem.detected_misconceptions = unresolved_misc
          mem.summary = summary_text
          if isinstance(last_page, int) and last_page > 0:
            mem.current_page = last_page

        await db.commit()
        logger.info(f"[MemorySummarizer] Updated SessionMemory for session {session_id} (page={getattr(mem, 'current_page', None)})")
        
        if advance_plan:
            from app.agents.classroom_agent.services.lesson_plan_service import lesson_plan_service
            await lesson_plan_service.advance_step(db, str(session_id))

  except Exception as e:
    logger.error(f"[MemorySummarizer] Failed to summarize session memory: {e}")
