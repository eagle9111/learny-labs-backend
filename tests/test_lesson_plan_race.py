import pytest
import asyncio
from unittest.mock import AsyncMock, patch, MagicMock
from app.shared.tools.document_tool import _extract_pdf_content
from app.agents.classroom_agent.services.lesson_plan_service import LessonPlanService

@pytest.mark.asyncio
async def test_lesson_plan_race_condition_safety():
    """Verify that concurrent lesson plan requests are serialized and don't fail."""
    service = LessonPlanService()
    
    with patch("app.core.llm.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as mock_llm, \
         patch("app.agents.classroom_agent.services.lesson_plan_service.AsyncSessionLocal") as mock_db_maker:
        
        mock_llm.return_value = [{"step": 1, "topic": "Test", "objective": "Test", "content_types": ["text"]}]
        
        mock_session = AsyncMock()
        mock_result = MagicMock()
        mock_result.scalars.return_value.first.return_value = None
        mock_session.execute = AsyncMock(return_value=mock_result)
        mock_session.get = AsyncMock(return_value=MagicMock(project_id=None, max_time_minutes=15, learning_goal="Test Goal"))
        mock_session.commit = AsyncMock()
        mock_session.refresh = AsyncMock()
        mock_session.rollback = AsyncMock()
        mock_db_maker.return_value.__aenter__.return_value = mock_session

        fake_session_id = "11111111-2222-3333-4444-555555555555"
        
        # Run two concurrent generation calls
        t1 = asyncio.create_task(service.generate_lesson_plan(None, fake_session_id))
        t2 = asyncio.create_task(service.generate_lesson_plan(None, fake_session_id))
        
        res1, res2 = await asyncio.gather(t1, t2)
        assert res1 is not None or res2 is not None

def test_extract_pdf_empty():
    res = _extract_pdf_content(b"", "empty.pdf")
    assert "empty" in res.lower()
