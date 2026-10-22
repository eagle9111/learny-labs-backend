"""Speech delivery must not wait on unrelated provider tokens or tool rounds."""
import asyncio
import json
import uuid
from contextlib import ExitStack, contextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from google.genai import types
from app.core.llm import LLMStreamChunk, ToolCall, ToolCallFunction
from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService
from app.agents.classroom_agent.services.streaming.tts_chunker import extract_tts_text_chunks

MODULE = 'app.agents.classroom_agent.services.classroom_agent_service.'


@contextmanager
def mocked_turn(stream, synthesize, route=None):
    prompt = 'Explain gravity in simple words'
    db = AsyncMock()
    db.add = MagicMock()
    result = MagicMock()
    result.scalars.return_value.first.return_value = None
    db.execute.return_value = result
    session = MagicMock()
    session.__aenter__ = AsyncMock(return_value=db)
    session.__aexit__ = AsyncMock(return_value=False)
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + 'AsyncSessionLocal', return_value=session))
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
        stack.enter_context(patch(MODULE + 'tts_service.synthesize', side_effect=synthesize))
        if route:
            stack.enter_context(patch(MODULE + 'route_tool_call', side_effect=route))
        yield ClassroomAgentService()._do_generate_stream(
            session_id=str(uuid.uuid4()), prompt=prompt, system_instruction='You are a tutor.',
            tools=[types.Tool(function_declarations=[types.FunctionDeclaration(name='manage_board_grid')])],
            db=None, gender='female', turn_id='audio-test',
        )


@pytest.mark.asyncio
async def test_ready_audio_is_delivered_while_provider_waits_for_next_token():
    delivered = asyncio.Event()
    async def stream(**kwargs):
        yield LLMStreamChunk(text='Gravity attracts objects toward each other. ')
        await delivered.wait()
        yield LLMStreamChunk(text='Mass affects this attraction.')
    async def synthesize(*args):
        return 'audio-bytes'
    with mocked_turn(stream, synthesize) as turn:
        async def collect():
            events = []
            async for chunk in turn:
                event = json.loads(chunk.removeprefix('data: '))
                events.append(event)
                if event['type'] == 'audio':
                    delivered.set()
            return events
        events = await asyncio.wait_for(collect(), 1)
    assert delivered.is_set()
    first_audio = next(i for i, event in enumerate(events) if event['type'] == 'audio')
    second_text = next(i for i, event in enumerate(events) if event['type'] == 'transcript' and 'Mass affects' in event['text'])
    assert first_audio < second_text
    assert events[-1]['type'] == 'turn_complete'


@pytest.mark.asyncio
async def test_unpunctuated_round_delivers_speech_before_tool_execution_finishes():
    started, delivered = asyncio.Event(), asyncio.Event()
    calls = 0
    async def stream(**kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            yield LLMStreamChunk(text='We can compare the attraction between two objects')
            yield LLMStreamChunk(tool_calls=[ToolCall(id='board', function=ToolCallFunction(
                name='manage_board_grid', arguments=json.dumps({'action':'add','content_type':'text','content':'Gravity attracts masses'})))])
        else:
            yield LLMStreamChunk(text='More mass produces stronger attraction.')
    async def synthesize(*args):
        started.set()
        return 'audio-bytes'
    async def route(*args):
        await asyncio.wait_for(started.wait(), .2)
        await asyncio.wait_for(delivered.wait(), .2)
        return {'status':'success'}, []
    with mocked_turn(stream, synthesize, route) as turn:
        async def collect():
            events = []
            async for chunk in turn:
                event = json.loads(chunk.removeprefix('data: '))
                events.append(event)
                if event['type'] == 'audio':
                    delivered.set()
            return events
        events = await asyncio.wait_for(collect(), 1)
    assert started.is_set() and delivered.is_set()
    assert not any(event.get('type') == 'agent_pipeline_log' and event.get('label') == 'Repairing a failed step...' for event in events)
    assert calls == 2


@pytest.mark.parametrize('punctuation', ['؟', '。', '！', '？'])
def test_sentence_boundaries_in_session_languages(punctuation):
    remaining, ready = extract_tts_text_chunks('هل ترى الفرق' + punctuation + ' الآن نكمل')
    assert ready == ['هل ترى الفرق' + punctuation]
    assert remaining == 'الآن نكمل'


@pytest.mark.asyncio
async def test_parallel_synthesis_keeps_spoken_sentences_in_order():
    first_started, release_first, delivered = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async def stream(**kwargs):
        yield LLMStreamChunk(text='First sentence is intentionally synthesized slowly. Second sentence finishes synthesis sooner. ')
        await delivered.wait()
    async def synthesize(text, *args):
        if text.startswith('First'):
            first_started.set()
            await release_first.wait()
            return 'first-audio'
        await first_started.wait()
        release_first.set()
        return 'second-audio'
    with mocked_turn(stream, synthesize) as turn:
        async def collect():
            audio = []
            async for chunk in turn:
                event = json.loads(chunk.removeprefix('data: '))
                if event['type'] == 'audio':
                    audio.append(event['audioContent'])
                    if len(audio) == 2:
                        delivered.set()
            return audio
        audio = await asyncio.wait_for(collect(), 1)
    assert audio == ['first-audio', 'second-audio']
