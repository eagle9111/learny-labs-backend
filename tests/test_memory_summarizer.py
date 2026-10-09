import uuid
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from app.agents.classroom_agent.services.memory_summarizer import summarize_session_memory
from app.models.session_memory import SessionMemory

@pytest.mark.asyncio
async def test_memory_summarizer_coerces_lists_to_strings():
    """Verify that JSON lists returned by LLM are safely converted to strings for Postgres Text columns."""
    fake_session_id = uuid.uuid4()
    transcripts = [
        {"sender": "user", "text": "I get slope now!"},
        {"sender": "ai", "text": "Excellent work!"}
    ]

    mock_llm_response = {
        "topics_mastered": ["Algebra", "Linear Equations"],
        "topics_pending": ["Quadratic Equations", "Polynomials"],
        "unresolved_misconceptions": ["Confusing slope with y-intercept"],
        "summary": "Student demonstrated good grasp of linear systems.",
        "advance_lesson_plan": True,
        "last_studied_page": 2,
    }

    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars().first.return_value = None  # No existing memory
    mock_db.execute.return_value = mock_result

    with patch("app.core.llm.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as mock_gen_json, \
         patch("app.agents.classroom_agent.services.memory_summarizer.AsyncSessionLocal") as mock_session_local, \
         patch("app.agents.classroom_agent.services.lesson_plan_service.lesson_plan_service.advance_step", new_callable=AsyncMock) as mock_advance:

        mock_gen_json.return_value = mock_llm_response
        mock_session_local.return_value.__aenter__.return_value = mock_db

        await summarize_session_memory(fake_session_id, transcripts)

        # Ensure db.add was called with a SessionMemory instance where fields are strings
        mock_db.add.assert_called_once()
        added_mem = mock_db.add.call_args[0][0]
        assert isinstance(added_mem, SessionMemory)
        assert isinstance(added_mem.topics_mastered, str)
        assert "Algebra, Linear Equations" == added_mem.topics_mastered
        assert isinstance(added_mem.topics_pending, str)
        assert "Quadratic Equations, Polynomials" == added_mem.topics_pending
        assert isinstance(added_mem.detected_misconceptions, str)
        assert "Confusing slope with y-intercept" == added_mem.detected_misconceptions
        assert added_mem.current_page is None  # Only verified document navigation sets the cursor.
        mock_db.commit.assert_awaited_once()
        mock_advance.assert_awaited_once_with(mock_db, str(fake_session_id))
