"""Regression: speech must not substitute for a requested board mutation."""
import json
import uuid
from contextlib import ExitStack
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


@pytest.mark.parametrize('text', [
    'This demonstrates the working principle of an engine.',
    'The running time is O(n log n).',
    'The simulation is not ready yet.',
    'The preview is not working yet.',
    'المحاكاة ليست جاهزة بعد',
])
def test_conceptual_or_negative_simulation_explanations_are_not_readiness_claims(text):
    from app.agents.classroom_agent.services.simulation_claim_guard import has_unverified_readiness_claim
    assert not has_unverified_readiness_claim(text)


@pytest.mark.parametrize('text', ['It is ready!', 'The simulation is now running.', 'Click the start button.', 'المحاكاة جاهزة'])
def test_positive_simulation_claims_still_require_browser_evidence(text):
    from app.agents.classroom_agent.services.simulation_claim_guard import has_unverified_readiness_claim
    assert has_unverified_readiness_claim(text)
from google.genai import types
from app.core.llm import LLMStreamChunk, ToolCall, ToolCallFunction
from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService
from app.agents.classroom_agent.services.board_command_service import (
    requests_board_clear, requests_simulation, requests_missing_simulation,
)
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse

MODULE = 'app.agents.classroom_agent.services.classroom_agent_service.'

@pytest.mark.parametrize('prompt', [
    'Okay. Clear the board and give me other simulation. For a motor of a car, how it work?',
    'Please wipe the whiteboard and explain engines.', 'امسح اللوحة ثم اعرض محاكاة',
])
def test_compound_clear_commands(prompt):
    assert requests_board_clear(prompt)

@pytest.mark.parametrize('prompt', [
    'What happens if I clear the board?', 'Do not clear the board.',
    'Explain how to clear the board.', 'The tutor said "clear the board".',
])
def test_clear_commands_do_not_match_discussion_or_negation(prompt):
    assert not requests_board_clear(prompt)

@pytest.mark.parametrize('prompt,expected', [
    ('Give me another simulation of a car engine', True),
    ('Simulate a four-stroke engine', True),
    ('For me, emerge sort simulation.', True),
    ('merge sort simulation', True),
    ('How does an engine work?', False),
    ('Explain the current simulation', False), ('What is a simulation?', False),
    ("Don't create a simulation", False), ('Explain without a simulation', False),
])
def test_simulation_request_detection(prompt, expected):
    assert requests_simulation(prompt) == expected


def text_stream(text):
    async def stream():
        yield LLMStreamChunk(text=text)
    return stream()


def simulation_stream():
    async def stream():
        yield LLMStreamChunk(text='It is ready! Click START.', tool_calls=[ToolCall(
            id='engine-render', function=ToolCallFunction(name='render_simulation', arguments=json.dumps({
                'title': 'Four-stroke engine', 'code': 'function draw(ctx,width,height,time,params){ctx.fillRect(0,0,20,20);}',
            })),
        )])
    return stream()


@pytest.fixture
def agent_environment():
    with ExitStack() as stack:
        db = AsyncMock()
        result = MagicMock()
        result.first.return_value = None
        result.scalars.return_value.all.return_value = []
        result.scalars.return_value.first.return_value = None
        db.execute.return_value = result
        context = MagicMock()
        context.__aenter__ = AsyncMock(return_value=db)
        context.__aexit__ = AsyncMock(return_value=False)
        stack.enter_context(patch(MODULE + 'AsyncSessionLocal', return_value=context))
        stack.enter_context(patch('app.shared.services.guardrails_service.guardrails_service.evaluate_for_minor',
                                 new=AsyncMock(side_effect=lambda **kwargs: SimpleNamespace(sanitized_text=kwargs['prompt'], is_safe=True))))
        stack.enter_context(patch(MODULE + 'session_archive_service.save_classroom_transcript', new=AsyncMock()))
        history = stack.enter_context(patch(MODULE + 'build_history_contents', new=AsyncMock(return_value=[
            types.Content(role='user', parts=[types.Part.from_text(text='Create an engine simulation.')]),
        ])))
        stack.enter_context(patch(MODULE + 'resolve_tts_language', new=AsyncMock(return_value='en-US')))
        stack.enter_context(patch(MODULE + 'resolve_max_output_tokens', new=AsyncMock(return_value=4096)))
        stack.enter_context(patch(MODULE + 'resolve_temperature', new=AsyncMock(return_value=0.7)))
        stack.enter_context(patch(MODULE + 'generate_user_input_study_instruction', new=AsyncMock(return_value=('', None))))
        stack.enter_context(patch(MODULE + 'tts_service.synthesize', new=AsyncMock(return_value=None)))
        stack.enter_context(patch(MODULE + 'finalize_turn', new=AsyncMock(return_value=None)))
        stack.enter_context(patch('app.agents.classroom_agent.services.agent_observability.trace_turn'))
        stream = stack.enter_context(patch(MODULE + 'llm_service.stream_chat'))
        route = stack.enter_context(patch(MODULE + 'route_tool_call', new=AsyncMock()))
        yield SimpleNamespace(stream=stream, route=route, history=history)


async def collect(prompt):
    return [json.loads(event.removeprefix('data: ')) async for event in ClassroomAgentService()._do_generate_stream(
        str(uuid.uuid4()), prompt, 'You are a tutor.',
    )]


@pytest.mark.asyncio
async def test_clear_and_simulation_execute_before_explanation(agent_environment):
    env = agent_environment
    env.stream.side_effect = [text_stream('Board is clear! Here is the simulation. Click START.'), simulation_stream(), text_stream('This model represents the four strokes of an engine.')]
    env.route.side_effect = [
        ({'status': 'success'}, [format_sse('board_grid_update', action='clear')]),
        ({'status': 'success'}, [format_sse('board_grid_update', action='add', content_type='simulation', content='engine-code')]),
    ]
    events = await collect('Okay. Clear the board and give me other simulation. For a motor of a car, how it work?')
    assert [call.args[0] for call in env.route.await_args_list] == ['manage_board_grid', 'render_simulation']
    assert env.route.await_args_list[0].args[1] == {'action': 'clear'}
    clear_index = next(i for i, e in enumerate(events) if e.get('action') == 'clear')
    add_index = next(i for i, e in enumerate(events) if e.get('content_type') == 'simulation')
    speech_index = next(i for i, e in enumerate(events) if e['type'] == 'transcript')
    assert clear_index < add_index < speech_index
    assert not any('Click START' in e.get('text', '') for e in events)
    assert not any(e['type'] == 'error' for e in events)
    assert events[-1]['type'] == 'turn_complete'
    assert env.stream.call_args_list[0].kwargs['max_tokens'] >= 8192


@pytest.mark.asyncio
async def test_missing_simulation_followup_is_repaired(agent_environment):
    env = agent_environment
    env.stream.side_effect = [simulation_stream(), text_stream('The engine model has been submitted to the board.')]
    env.route.return_value = ({'status': 'success'}, [format_sse('board_grid_update', action='add', content_type='simulation')])
    events = await collect("Where it is, I can't see it in the board.")
    assert env.route.await_args.args[0] == 'render_simulation'
    assert any(e.get('content_type') == 'simulation' for e in events)
    assert requests_missing_simulation("I can't see it", 'We discussed a simulation.')
    assert not requests_missing_simulation("I can't see it", 'We discussed a diagram.')


@pytest.mark.asyncio
async def test_repeated_descriptions_fail_honestly_without_phantom_canvas(agent_environment):
    env = agent_environment
    env.stream.side_effect = [text_stream('The simulation is ready! Click START.') for _ in range(3)]
    events = await collect('Give me a simulation of an engine.')
    env.route.assert_not_awaited()
    assert not any(e['type'] == 'transcript' for e in events)
    assert any(e['type'] == 'error' and 'No simulation was added' in e['message'] for e in events)
    assert events[-1]['type'] == 'turn_complete'


@pytest.mark.asyncio
async def test_plain_text_turn_finishes_without_undefined_job_state(agent_environment):
    env = agent_environment
    env.stream.return_value = text_stream('An engine converts fuel energy into mechanical motion.')
    env.route.return_value = ({'status': 'success'}, [])
    events = await collect('How does an engine work?')
    assert any('fuel energy' in e.get('text', '') for e in events)
    assert not any(e['type'] == 'error' for e in events)
    assert events[-1]['type'] == 'turn_complete'

@pytest.mark.asyncio
async def test_failed_clear_does_not_claim_success_or_start_replacement(agent_environment):
    env = agent_environment
    env.route.return_value = ({'status': 'error'}, [])
    events = await collect('Clear the board and show an engine simulation.')
    env.stream.assert_not_called()
    assert not any(e['type'] == 'transcript' for e in events)
    assert any(e['type'] == 'error' and 'could not be cleared' in e['message'] for e in events)


@pytest.mark.asyncio
async def test_failed_renderer_is_repaired_before_explanation(agent_environment):
    env = agent_environment
    env.stream.side_effect = [simulation_stream(), simulation_stream(), text_stream('The corrected model represents an engine.')]
    env.route.side_effect = [({'status': 'error', 'message': 'Invalid JavaScript'}, []),
                            ({'status': 'success'}, [format_sse('board_grid_update', action='add', content_type='simulation')])]
    events = await collect('Create an engine simulation.')
    assert env.route.await_count == 2
    assert not any('Click START' in e.get('text', '') for e in events)
    add_index = next(i for i, e in enumerate(events) if e.get('content_type') == 'simulation')
    speech_index = next(i for i, e in enumerate(events) if e['type'] == 'transcript')
    assert add_index < speech_index


@pytest.mark.asyncio
async def test_malformed_retries_keep_tools_available(agent_environment):
    env = agent_environment
    async def broken():
        yield LLMStreamChunk(finish_reason='length')
    env.stream.side_effect = [broken(), broken(), text_stream('Here is the explanation.')]
    await collect('Explain how engines work.')
    assert env.stream.call_count == 3
    assert all(call.kwargs['tools'] for call in env.stream.call_args_list)


@pytest.mark.asyncio
async def test_truncated_description_still_requires_simulation(agent_environment):
    env = agent_environment
    async def truncated():
        yield LLMStreamChunk(text='It is on the board.', finish_reason='length')
    env.stream.side_effect = [truncated(), simulation_stream(), text_stream('This models an engine.')]
    env.route.return_value = ({'status': 'success'}, [format_sse('board_grid_update', action='add', content_type='simulation')])
    events = await collect('Create an engine simulation.')
    env.route.assert_awaited_once()
    assert not any('It is on the board' in event.get('text', '') for event in events)
    messages = env.stream.call_args_list[-1].kwargs['messages']
    assert any('still unverified' in str(message) for message in messages)


@pytest.mark.asyncio
async def test_post_submission_false_readiness_is_rewritten_before_speech(agent_environment):
    env = agent_environment
    env.stream.side_effect = [simulation_stream(), text_stream('It is ready! Click the start button.'), text_stream('An engine converts heat into mechanical motion.')]
    env.route.return_value = ({'status': 'success'}, [format_sse('board_grid_update', action='add', content_type='simulation')])
    events = await collect('Create an engine simulation.')
    assert env.stream.call_count == 3
    assert not any('ready!' in e.get('text', '') or 'Click' in e.get('text', '') for e in events)
    assert any('mechanical motion' in e.get('text', '') for e in events)


@pytest.mark.asyncio
async def test_session_start_allows_introductory_card_then_spoken_followup(agent_environment):
    env = agent_environment
    async def board_stream():
        yield LLMStreamChunk(tool_calls=[ToolCall(id='intro-card', function=ToolCallFunction(
            name='manage_board_grid', arguments=json.dumps({'action': 'add', 'content': 'Engine basics'})))])
    env.stream.side_effect = [board_stream(), text_stream('Welcome! Let us explore engines. What do you already know about them?')]
    env.route.return_value = ({'status': 'success'}, [format_sse('board_grid_update', action='add', content_type='text')])
    events = await collect('[SESSION_START] Begin the lesson.')
    assert env.stream.call_count == 2
    assert any('Welcome!' in e.get('text', '') for e in events)
    assert not any(e['type'] == 'error' for e in events)


@pytest.mark.parametrize('prompt', ["Let's continue.", 'Okay. Go ahead.', 'continue', 'yes'])
@pytest.mark.asyncio
async def test_continuation_restores_graph_before_announcing_it(agent_environment, prompt):
    env = agent_environment
    async def graph_stream():
        yield LLMStreamChunk(text='Here is the graph on the board.', tool_calls=[ToolCall(
            id='restore-graph', function=ToolCallFunction(name='manage_board_grid', arguments=json.dumps({
                'action': 'add', 'content_type': 'json_chart', 'content': '{"points": [[5,3],[10,6]]}',
            })))])
    env.stream.side_effect = [
        text_stream('Let me get that problem back on the board so we can finish it.'),
        graph_stream(),
        text_stream("Here's the conversion graph problem on the board. We know 5 kilometers = 3 miles. What value do you get for 10 kilometers?"),
    ]
    env.route.return_value = ({'status': 'success'}, [format_sse('board_grid_update', action='add',
                                    content_type='json_chart', content='{"points": [[5,3],[10,6]]}')])
    events = await collect(prompt)
    env.route.assert_awaited_once()
    board = next(i for i, event in enumerate(events) if event.get('type') == 'board_grid_update')
    speech = next(i for i, event in enumerate(events) if event.get('type') == 'transcript')
    assert board < speech
    assert not any('Let me get' in event.get('text', '') for event in events)
    assert any('5 kilometers' in event.get('text', '') for event in events)
    assert not any(event['type'] == 'error' for event in events)


@pytest.mark.asyncio
async def test_question_only_card_does_not_verify_a_conversion_graph(agent_environment):
    env = agent_environment
    async def question_stream():
        yield LLMStreamChunk(tool_calls=[ToolCall(id='question', function=ToolCallFunction(
            name='manage_board_grid', arguments=json.dumps({'action': 'add', 'content_type': 'text',
                                                          'content': 'What value do you get for 10 kilometers?'})))])
    env.stream.side_effect = [question_stream()] + [text_stream(
        "Here's the conversion graph problem on the board. We know 5 kilometers = 3 miles."
    ) for _ in range(3)]
    env.route.return_value = ({'status': 'success'}, [format_sse('board_grid_update', action='add',
                           content_type='text', content='What value do you get for 10 kilometers?')])
    events = await collect("Let's continue.")
    assert not any(event['type'] == 'transcript' for event in events)
    assert any(event['type'] == 'error' and 'restoration' in event['message'] for event in events)


@pytest.mark.asyncio
async def test_failed_restore_never_announces_a_phantom_board(agent_environment):
    env = agent_environment
    async def restore_stream():
        yield LLMStreamChunk(tool_calls=[ToolCall(id='restore', function=ToolCallFunction(
            name='manage_board_grid', arguments=json.dumps({'action': 'restore', 'item_id': 'missing'})))])
    env.stream.side_effect = [restore_stream()] + [text_stream('The graph is back on the board.') for _ in range(3)]
    env.route.return_value = ({'status': 'error', 'message': 'Item not found'}, [])
    events = await collect('Okay. Go ahead.')
    assert not any(event['type'] == 'transcript' for event in events)
    assert any(event['type'] == 'error' for event in events)


@pytest.mark.parametrize('prompt', ["Let's continue.", 'Okay. Go ahead.', 'yes'])
def test_continuation_bypasses_generic_board_planner(prompt):
    from app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service import TurnBoardPipelineService
    assert not TurnBoardPipelineService.is_eligible_prompt(prompt, is_system_event=False)


@pytest.mark.asyncio
@pytest.mark.parametrize("speech", [
    "Use the same ratio to work out the next value.",
    "Let us look at page 2 next.",
])
async def test_continue_does_not_auto_advance_the_document_page(agent_environment, speech):
    env = agent_environment
    env.stream.return_value = text_stream(speech)
    env.route.return_value = ({'status': 'success'}, [])
    with patch('app.shared.services.document_progress_service.document_progress_service.get_active_document_and_page',
               new=AsyncMock()) as active_page:
        await collect("Let's continue.")
        active_page.assert_not_awaited()


@pytest.mark.asyncio
async def test_question_fallback_adds_without_replacing_existing_lesson_visual(agent_environment):
    env = agent_environment
    env.stream.return_value = text_stream('What value do you get for 10 kilometers?')
    env.route.return_value = ({'status': 'success'}, [])
    db = AsyncMock()
    rows = MagicMock()
    rows.first.return_value = None
    rows.scalars.return_value.first.return_value = None
    rows.scalars.return_value.all.return_value = [SimpleNamespace(
        id=uuid.uuid4(), content_type='image', content='worksheet-image', status='visible')]
    db.execute.return_value = rows
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=db)
    context.__aexit__ = AsyncMock(return_value=False)
    with patch(MODULE + 'AsyncSessionLocal', return_value=context):
        await collect('What should I work out next?')
    env.route.assert_awaited_once()
    assert env.route.await_args.args[1]['action'] == 'add'
    assert env.route.await_args.args[1]['content'] == 'What value do you get for 10 kilometers?'


def test_restored_worksheet_image_does_not_need_givens_in_its_url():
    from app.agents.classroom_agent.services.board_claim_guard import unsupported_board_claim
    assert not unsupported_board_claim(
        'The graph is on the board. Use 5 kilometers = 3 miles to find 10 kilometers.',
        [{'content_type': 'image', 'content': '/api/v1/documents/worksheet/pages/1'}],
        mutation_verified=True,
    )
