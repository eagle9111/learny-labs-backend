import asyncio
import json
import uuid
from contextlib import ExitStack
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from app.agents.classroom_agent.services.board_command_service import (
    is_clear_board_only,
    requests_document_action,
    promises_document_inspection,
)
from app.agents.classroom_agent.services.classroom_agent_service import ClassroomAgentService
from app.agents.classroom_agent.services.lesson_plan_service import LessonPlanService
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse

MODULE = 'app.agents.classroom_agent.services.classroom_agent_service.'

@pytest.mark.parametrize('prompt,expected', [
    ('First, the clear the board.', True), ('Clear the board', True),
    ('Please wipe the whiteboard.', True), ('امسح اللوحة', True),
    ('No. Just to clear the board. Keep it empty.', True),
    ('Clear the board. Keep it empty.', True),
    ('Just clear the board', True),
    ('Keep it empty', True),
    ('لا بس امسح اللوح وخليه فاضي', True),
    ('Clear the board and make a simulation', False),
    ('Clear the board and solve problem 1', False),
    ('What happens if I clear the board?', False), ('Continue explaining', False),
])
def test_complete_board_commands(prompt, expected):
    assert is_clear_board_only(prompt) == expected

@pytest.mark.asyncio
async def test_clear_command_skips_models_and_context_and_cancels_pending_board_output():
    db = AsyncMock()
    context = MagicMock()
    context.__aenter__ = AsyncMock(return_value=db)
    context.__aexit__ = AsyncMock(return_value=False)
    with ExitStack() as stack:
        stack.enter_context(patch(MODULE + 'AsyncSessionLocal', return_value=context))
        save = stack.enter_context(patch(MODULE + 'session_archive_service.save_classroom_transcript', new=AsyncMock()))
        route = stack.enter_context(patch(MODULE + 'route_tool_call', new=AsyncMock(return_value=({'status':'success'}, [format_sse('board_grid_update', action='clear')]))))
        stack.enter_context(patch(MODULE + 'resolve_tts_language', new=AsyncMock(return_value='en-US')))
        history = stack.enter_context(patch(MODULE + 'build_history_contents', new=AsyncMock(side_effect=AssertionError('No hydration for clear'))))
        model = stack.enter_context(patch(MODULE + 'llm_service.stream_chat', side_effect=AssertionError('No model for clear')))
        events = [json.loads(event.removeprefix('data: ')) async for event in ClassroomAgentService()._do_generate_stream(str(uuid.uuid4()), 'First, the clear the board.', '')]
    route.assert_awaited_once()
    assert route.call_args.args[:2] == ('manage_board_grid', {'action':'clear'})
    assert save.await_count == 2
    history.assert_not_awaited()
    model.assert_not_called()
    board_events = [event for event in events if event['type'] == 'board_grid_update']
    transcripts = [event for event in events if event['type'] == 'transcript']
    assert board_events[0]['action'] == 'clear'
    assert transcripts[0]['text'] == 'Board cleared.'
    assert events[-1]['type'] == 'turn_complete'

@pytest.mark.asyncio
async def test_slow_lesson_planning_is_detached_and_deduplicated():
    service = LessonPlanService()
    entered = asyncio.Event()
    release = asyncio.Event()
    async def slow(*args):
        entered.set()
        await release.wait()
    with patch.object(service, 'generate_lesson_plan', side_effect=slow) as generate:
        service.schedule_lesson_plan('session')
        task = service._pending_plans['session']
        await asyncio.wait_for(entered.wait(), .2)
        service.schedule_lesson_plan('session')
        assert not task.done()
        generate.assert_awaited_once()
        release.set()
        await task
        assert not service._pending_plans


@pytest.mark.parametrize('prompt,expected', [
    ('ive added other worksheet of math', True),
    ('I uploaded a new worksheet', True),
    ('I added another worksheet', True),
    ('Here is the math worksheet', True),
    ('Check the document I uploaded', True),
    ('Look at this worksheet', True),
    ('أضفت ورقة عمل جديدة', True),
    ('رفعت ملف جديد', True),
    ('Let us continue with problem 2', False),
    ('What is gravity?', False),
])
def test_requests_document_action(prompt, expected):
    assert requests_document_action(prompt) == expected


@pytest.mark.parametrize('text,expected', [
    ("Great! I see you've added a new worksheet. Let me take a look at what's on it so we can jump right in.", True),
    ("I'll have a look at the worksheet right now.", True),
    ("Give me a moment to check what's on it.", True),
    ("Let's look at the document to see what we have.", True),
    ("خليني أشوف ورقة العمل", True),
    ("Here is problem 1 from page 1: solve 2x + 4 = 10.", False),
    ("The answer is 42.", False),
])
def test_promises_document_inspection(text, expected):
    assert promises_document_inspection(text) == expected


def test_extract_board_problem_card_with_conversion_table():
    from app.agents.classroom_agent.services.board_command_service import (
        extract_board_problem_card,
        strip_markdown_tables_for_transcript,
    )

    sample_ai_text = (
        "Let me create some fresh practice problems for you right here. Here's a new set of conversion graph questions:, "
        "Problem 2: Converting Kilometers to Miles The conversion ratio is 5 kilometers = 3 miles. Complete the table and draw the conversion graph: "
        "| Kilometers | 5 | 10 | 15 | 20 | 25 | |, |, |, |, |, |, | | Miles |? |? | "
        "Question 2a: Fill in the missing values for miles when kilometers are 10, 15, 20, and 25. , "
        "Here's an interactive version so you can see it visually!"
    )

    card_title, card_content, clean_dialogue = extract_board_problem_card(sample_ai_text)

    # 1. Card Title
    assert card_title == "Problem 2: Converting Kilometers to Miles"

    # 2. Card Content contains problem description, table, and questions
    assert "Converting Kilometers to Miles" in card_content
    assert "| Kilometers | 5 | 10 | 15 | 20 | 25 |" in card_content
    assert "| Miles |? |? |" in card_content
    assert "**Question 2a:**" in card_content
    assert "Here's an interactive version" not in card_content

    # 3. Clean dialogue has no pipe table and preserves conversational guidance
    assert "|" not in clean_dialogue
    assert "Here's a new set of conversion graph questions" in clean_dialogue
    assert "Here's an interactive version so you can see it visually!" in clean_dialogue

    # 4. strip_markdown_tables_for_transcript
    table_stripped = strip_markdown_tables_for_transcript(sample_ai_text)
    assert "|" not in table_stripped
    assert "Kilometers" not in table_stripped or "Problem 2" in table_stripped

