import uuid
import pytest
from unittest.mock import AsyncMock, patch
from app.agents.classroom_agent.tools import board_tool

@pytest.mark.asyncio
async def test_manage_board_grid_replace_atomically_clears_and_adds():
    fake_session_id = str(uuid.uuid4())
    mock_db = AsyncMock()

    with patch("app.agents.classroom_agent.services.board_manager_service.board_manager_service.clear_board", new_callable=AsyncMock) as mock_clear, \
         patch("app.agents.classroom_agent.services.board_manager_service.board_manager_service.add_item", new_callable=AsyncMock) as mock_add, \
         patch("app.agents.classroom_agent.services.session_archive_service.session_archive_service.save_classroom_board_note", new_callable=AsyncMock):

        mock_clear.return_value = [{"id": "item-old-1"}]
        mock_add.return_value = (
            {
                "status": "added",
                "item": {
                    "id": "item-new-2",
                    "content": "### Problem 1\nFind the derivative of $3x^4$",
                    "content_type": "text",
                    "priority": "medium",
                }
            },
            []
        )

        res, sse_chunks = await board_tool.execute(
            {
                "action": "replace",
                "content": "### Problem 1\nFind the derivative of $3x^4$",
                "content_type": "text",
            },
            mock_db,
            fake_session_id
        )

        # 1. Assert clear_board was called
        mock_clear.assert_awaited_once_with(mock_db, fake_session_id)
        # 2. Assert add_item was called with the new problem
        mock_add.assert_awaited_once()
        assert res["status"] == "success"
        assert "(board wiped)" in res["result"]
        assert "item-new-2" in res["result"]

        # 3. Verify SSE events: remove/clear followed by add
        event_str = "".join(sse_chunks)
        assert "clear" in event_str
        assert "add" in event_str
        assert "item-new-2" in event_str
