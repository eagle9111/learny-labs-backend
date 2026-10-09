import json
import asyncio
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from google.genai import types
from app.core.llm import LLMStreamChunk, ToolCall, ToolCallFunction
from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService

MODULE = 'app.agents.classroom_agent.services.classroom_agent_service.'


import json
import asyncio
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from google.genai import types
from app.core.llm import LLMStreamChunk, ToolCall, ToolCallFunction
from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService

MODULE = 'app.agents.classroom_agent.services.classroom_agent_service.'


@pytest.mark.asyncio
async def test_inline_simulation_generation_and_teaching():
    """Verifies that simulation requests are handled inline via the agent toolchain in a single cohesive turn."""
    prompt = "Build a bubble sort simulation and explain the board"
    stream_calls = 0

    async def stream(**kwargs):
        nonlocal stream_calls
        stream_calls += 1
        tools = kwargs.get('tools') or []
        names = {tool.function.name for tool in tools}
        assert 'render_simulation' in names

        if stream_calls == 1:
            yield LLMStreamChunk(tool_calls=[
                ToolCall(
                    id='sim-call-1',
                    function=ToolCallFunction(
                        name='render_simulation',
                        arguments=json.dumps({
                            'title': 'Bubble Sort Simulation',
                            'code': 'ctx.fillRect(0,0,10,10);',
                            'parameters': [{'name': 'Speed', 'key': 'speed', 'type': 'slider', 'min': 1, 'max': 5, 'default': 1}]
                        })
                    )
                )
            ])
            return

        yield LLMStreamChunk(text='In bubble sort, we examine neighboring values and compare them before changing their order.')

    db = AsyncMock()
    db.add = MagicMock()
    result = MagicMock()
    result.first.return_value = None
    result.scalars.return_value.first.return_value = None
    db.execute.return_value = result
    session_context = MagicMock()
    session_context.__aenter__ = AsyncMock(return_value=db)
    session_context.__aexit__ = AsyncMock(return_value=False)

    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + 'AsyncSessionLocal', return_value=session_context))
        for name, value in [
            ('build_history_contents', [types.Content(role='user', parts=[types.Part.from_text(text=prompt)])]),
            ('resolve_tts_language', 'en-US'), ('resolve_max_output_tokens', 4096),
            ('resolve_temperature', .2), ('generate_user_input_study_instruction', ('', None)),
            ('session_archive_service.save_classroom_transcript', None), ('finalize_turn', None),
        ]:
            stack.enter_context(patch(MODULE + name, new=AsyncMock(return_value=value)))
        stack.enter_context(patch('app.shared.services.guardrails_service.guardrails_service.evaluate_for_minor',
                                 new=AsyncMock(return_value=SimpleNamespace(is_safe=True, sanitized_text=prompt))))
        stack.enter_context(patch(MODULE + 'llm_service.stream_chat', side_effect=stream))
        stack.enter_context(patch(MODULE + 'tts_service.synthesize', new=AsyncMock(return_value='FALLBACK_TO_WEB_TTS')))
        route = stack.enter_context(patch(MODULE + 'route_tool_call', new=AsyncMock(return_value=(
            {'status': 'success', 'result': 'Mounted simulation'},
            ['data: {"type":"board_grid_update","action":"add"}\n\n']
        ))))

        service = ClassroomAgentService()
        async def collect():
            return [json.loads(chunk.removeprefix('data: ')) async for chunk in service._do_generate_stream(
                session_id=str(uuid.uuid4()), prompt=prompt, system_instruction='You are a tutor.',
                tools=[types.Tool(function_declarations=[types.FunctionDeclaration(name='render_simulation'), types.FunctionDeclaration(name='render_code_node')])],
                db=None, gender='female', turn_id='test-turn',
            )]
        events = await asyncio.wait_for(collect(), 5)

    assert route.await_count == 1
    speeches = [event['text'] for event in events if event['type'] == 'transcript']
    assert any('neighboring values' in text for text in speeches)
    assert events[-1]['type'] == 'turn_complete'

