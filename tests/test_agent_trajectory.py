import pytest
import uuid
import json
from unittest.mock import MagicMock, AsyncMock, patch, ANY

from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService
from google.genai import types

# Fake Stream Generators
async def fake_llm_stream_tool(*args, **kwargs):
    class FakeCall:
        def __init__(self):
            self.name = "manage_board_grid"
            self.args = {"action": "add", "text": "Prime Numbers: 2, 3, 5"}
            self.id = "call_123"
    class FakePart:
        def __init__(self): self.function_call = FakeCall()
    class FakeContent:
        def __init__(self): self.parts = [FakePart()]
    class FakeCandidate:
        def __init__(self): self.content = FakeContent()
    class FakeResponse:
        def __init__(self):
            self.text = None
            self.candidates = [FakeCandidate()]
            self.function_calls = [FakeCall()]
    yield FakeResponse()

async def fake_llm_stream_text(*args, **kwargs):
    class FakeCandidate:
        def __init__(self): self.content = None
    class FakeResponse:
        def __init__(self):
            self.text = "I have drawn the table."
            self.candidates = [FakeCandidate()]
            self.function_calls = []
    yield FakeResponse()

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
        with patch('app.shared.services.llm_resilience_service.llm_resilience_service.generate_content_stream_safe', new_callable=AsyncMock) as mock_stream_safe:
            # First LLM call yields a tool, second yields text and stops
            mock_stream_safe.side_effect = [fake_llm_stream_tool(), fake_llm_stream_text()]
            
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

                assert mock_stream_safe.call_count == 2
                mock_route_tool.assert_called_once_with(
                    "manage_board_grid",
                    {"action": "add", "text": "Prime Numbers: 2, 3, 5"},
                    ANY,
                    session_id
                )
                
                assert any('step": "tool_exec"' in event for event in emitted_events)
                assert any("I have drawn the table" in event for event in emitted_events)
