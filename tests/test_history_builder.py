import pytest
import uuid
from unittest.mock import MagicMock, AsyncMock
from google.genai import types
from app.agents.classroom_agent.services.hydration.history_builder import build_history_contents

@pytest.mark.asyncio
async def test_build_history_contents_appends_prompt_after_model_role():
    session_id = str(uuid.uuid4())
    mock_db = MagicMock()
    
    # Mock summary -> None
    mock_db.execute.return_value.scalars.return_value.first.return_value = None
    # Mock board items -> []
    mock_db.execute.return_value.scalars.return_value.all.side_effect = [
        [], # Board items
        [
            MagicMock(sender="user", text="Hello"),
            MagicMock(sender="ai", text="Hi there!")
        ] # Transcripts
    ]

    contents = await build_history_contents(mock_db, session_id, "[SYSTEM EVENT: Idle ping]")
    assert len(contents) > 0
    assert contents[-1].role == "user"
    assert "[SYSTEM EVENT: Idle ping]" in contents[-1].parts[-1].text

@pytest.mark.asyncio
async def test_build_history_contents_empty_history():
    session_id = str(uuid.uuid4())
    mock_db = MagicMock()
    mock_db.execute.return_value.scalars.return_value.first.return_value = None
    mock_db.execute.return_value.scalars.return_value.all.side_effect = [[], []]

    contents = await build_history_contents(mock_db, session_id, "Hello world")
    assert len(contents) == 1
    assert contents[0].role == "user"
    assert "<student_input>Hello world</student_input>" in contents[0].parts[0].text
