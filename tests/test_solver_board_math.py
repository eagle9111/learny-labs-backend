from unittest.mock import AsyncMock, patch
import json

import pytest
from app.agents.classroom_agent.tools import solve_problem_executor
from app.shared.services.tts_service import clean_markdown_for_tts


PROBLEM = 'Simplify A = 7/4 - (3/4) / ((1/2 - 2)^2) into an irreducible fraction.'


@pytest.mark.asyncio
@pytest.mark.parametrize('mode', ['guided', 'full'])
async def test_solver_uses_typed_math_blocks_and_keeps_guided_answers_private(mode):
    response = {
        'step_1': [
            {'type': 'text', 'content': 'Start inside the parentheses.'},
            {'type': 'math', 'latex': r'\frac{1}{2} - 2'},
        ],
        'step_2': [{'type': 'math', 'latex': r'\left(-\frac{3}{2}\right)^2 = \frac{9}{4}'}],
        'step_3': [{'type': 'math', 'latex': r'\frac{7}{4} - \frac{1}{3} = \frac{17}{12}'}],
        'step_4_final_answer': [{'type': 'text', 'content': 'The numerator and denominator have no common factor.'}],
        'student_prompt': 'How would you write two with denominator two?',
        'final_expression': '17/12',
    }
    with patch.object(solve_problem_executor.llm_service, 'generate_json_from_prompt', AsyncMock(return_value=response)), \
         patch.object(solve_problem_executor.board_tool, 'execute', AsyncMock(return_value=({}, []))) as board, \
         patch('app.shared.services.cache_service.cache_service.set', AsyncMock()):
        result, _ = await solve_problem_executor.execute({'problem_statement': PROBLEM, 'solution_mode': mode}, None, 'math-test')
        content = board.await_args.args[0]['content']
    assert result['status'] == 'success'
    assert result['problem_type'] == 'simplification'
    assert r'\frac{1}{2} - 2' in content
    assert '```math' not in content and '\n$\n' not in content
    if mode == 'full':
        assert result['is_verified'] is True
        assert result['final_expression'] == '17/12'
        assert r'\frac{17}{12}' in content
        assert 'Verified result' in content
    else:
        assert result['waiting_for_student'] is True
        assert result['final_expression'] is None
        assert r'\frac{17}{12}' not in content
        assert 'Your turn' in content


def test_speech_cleanup_handles_nested_fractions_without_raw_commands():
    speech = clean_markdown_for_tts(r'The ratio is $\frac{\frac{3}{4}}{\frac{9}{4}}$, and A is 17/12.')
    assert 'frac' not in speech and '\\' not in speech
    assert '3 over 4 over 9 over 4' in speech
    assert '17 over 12' in speech


@pytest.mark.asyncio
async def test_tts_chunker_emits_fallback_text_instead_of_treating_it_as_encoded_audio():
    from app.agents.classroom_agent.services.streaming.tts_chunker import process_tts_chunk
    with patch('app.agents.classroom_agent.services.streaming.tts_chunker.tts_service.synthesize', AsyncMock(side_effect=['FALLBACK_TO_WEB_TTS', 'YQ=='])):
        _, chunks = await process_tts_chunk('First sentence with enough text. Second sentence with enough text. ', 'en-US', 'default')
    events = [json.loads(chunk.split('data: ', 1)[1]) for chunk in chunks]
    assert [event['type'] for event in events] == ['audio_fallback', 'audio']
    assert events[0]['text'].startswith('First sentence')
    assert events[1]['audioContent'] == 'YQ=='
