import pytest
import uuid
import json
from unittest.mock import MagicMock, AsyncMock, patch, ANY

from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService
from app.core.llm import LLMStreamChunk, ToolCall, ToolCallFunction

# Fake Stream Generators
async def fake_llm_stream_tool(*args, **kwargs):
    tc = ToolCall(
        id="call_123",
        function=ToolCallFunction(
            name="manage_board_grid",
            arguments=json.dumps({"action": "add", "text": "Prime Numbers: 2, 3, 5"})
        )
    )
    yield LLMStreamChunk(text="", tool_calls=[tc])

async def fake_llm_stream_text(*args, **kwargs):
    yield LLMStreamChunk(text="I have drawn the table.")

@pytest.mark.asyncio
async def test_agent_trajectory_calls_board_grid():
    """
    Test that if a user asks for prime numbers on the board, 
    the agent successfully extracts the tool call and routes it.
    """
    session_id = str(uuid.uuid4())
    mock_db = MagicMock()
    
    mock_db.query.return_value.filter.return_value.order_by.return_value.all.return_value = []
    mock_db.query.return_value.filter.return_value.first.return_value = None

    service = ClassroomAgentService()

    # Patch session_archive_service to avoid DB SQLAlchemy initialization errors
    with patch('app.agents.classroom_agent.services.classroom_agent_service.session_archive_service.save_classroom_transcript'):
        with patch('app.agents.classroom_agent.services.classroom_agent_service.llm_service.stream_chat') as mock_stream:
            # First LLM call yields a tool, second yields text and stops
            mock_stream.side_effect = [fake_llm_stream_tool(), fake_llm_stream_text()]
            
            with patch('app.agents.classroom_agent.services.classroom_agent_service.route_tool_call', new_callable=AsyncMock) as mock_route_tool:
                mock_route_tool.return_value = ({"status": "success"}, ["event: agent_pipeline_log\ndata: {\"step\": \"tool_exec\"}\n\n"])

                generator = service.generate_classroom_stream_response(
                    session_id=session_id,
                    prompt="Draw a table showing the first 3 prime numbers.",
                    system_instruction="You are a tutor.",
                    db=mock_db
                )

                emitted_events = []
                async for chunk in generator:
                    emitted_events.append(chunk)

                # Assert that route_tool_call was called with 'manage_board_grid'
                assert mock_route_tool.called
                call_args = mock_route_tool.call_args[0]
                assert call_args[0] == "manage_board_grid"
                assert call_args[1].get("action") == "add"
                assert "Prime Numbers" in call_args[1].get("text", "")

                # Assert that we received turn completion
                assert any("turn_complete" in event for event in emitted_events)
