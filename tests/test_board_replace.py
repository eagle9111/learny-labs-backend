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


@pytest.mark.asyncio
async def test_delete_active_board_item_returns_204():
    from app.api.v1.routes.classroom import delete_active_board_item
    from unittest.mock import MagicMock
    from app.models.user import User

    session_id = str(uuid.uuid4())
    item_id = str(uuid.uuid4())

    mock_user = MagicMock(spec=User)
    mock_user.id = 123

    mock_db = AsyncMock()
    mock_session = MagicMock()
    mock_session.user_id = 123

    mock_item = MagicMock()
    mock_item.id = uuid.UUID(item_id)
    mock_item.session_id = uuid.UUID(session_id)
    mock_item.status = "active"

    mock_res_session = MagicMock()
    mock_res_session.scalars.return_value.first.return_value = mock_session

    mock_res_item = MagicMock()
    mock_res_item.scalars.return_value.first.return_value = mock_item

    mock_db.execute.side_effect = [mock_res_session, mock_res_item]

    resp = await delete_active_board_item(
        session_id=session_id,
        item_id=item_id,
        current_user=mock_user,
        db=mock_db
    )

    assert resp.status_code == 204
    assert mock_item.status == "hidden"
    mock_db.commit.assert_awaited_once()

