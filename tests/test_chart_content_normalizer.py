import json
import pytest
from app.agents.classroom_agent.services.board_content_normalizer import normalize_chart_content


@pytest.mark.parametrize('payload', [
    'not json', '{}', '{"type":"bar","data":[]}',
    '{"type":"bar","data":[{"name":"A"}]}',
    '{"type":"bar","data":[{"name":"A","value":"invalid"}]}',
    '{"type":"scatter","data":[{"x":1}]}',
    '{"type":"bar","data":[{"name":"A","value":NaN}]}',
    '{"type":"bar","labels":["A","B"],"datasets":[{"data":[1]}]}',
    '{"type":"bar","data":[{"name":"Sample","value":100}]}',
])
def test_invalid_charts_never_invent_placeholder_or_zero_values(payload):
    with pytest.raises(ValueError):
        normalize_chart_content(payload)


@pytest.mark.asyncio
@pytest.mark.parametrize('content_type', ['json_chart', 'text'])
async def test_invalid_chart_replacement_preserves_existing_board(content_type):
    from unittest.mock import AsyncMock, patch
    from app.agents.classroom_agent.tools.board_tool import execute
    from app.agents.classroom_agent.services.board_manager_service import board_manager_service
    with patch.object(board_manager_service, 'clear_board', new_callable=AsyncMock) as clear:
        result, events = await execute({'action': 'replace', 'content_type': content_type,
                                        'content': '{"type":"bar","data":[]}'}, object(), 'session')
    assert result['status'] == 'error'
    assert 'resubmit' in result['message']
    assert events == []
    clear.assert_not_called()


@pytest.mark.asyncio
async def test_saved_placeholder_chart_is_hidden_on_restore():
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.agents.classroom_agent.services.board_manager_service import board_manager_service
    placeholder = MagicMock(id='legacy', content_type='json_chart', content='{"type":"bar","data":[{"name":"Sample","value":100}]}')
    real_chart = MagicMock(id='real', content_type='json_chart', content='{"type":"bar","title":"Measured force","data":[{"name":"Sample","value":100}]}')
    result = MagicMock()
    result.scalars.return_value.all.return_value = [placeholder, real_chart]
    db = MagicMock(execute=AsyncMock(return_value=result))
    with patch.object(board_manager_service, 'remove_item', new_callable=AsyncMock) as remove:
        await board_manager_service.remove_legacy_placeholders(db, '00000000-0000-0000-0000-000000000001')
    remove.assert_awaited_once_with(db, '00000000-0000-0000-0000-000000000001', 'legacy')

def test_normalize_cartesian_quadratic_graph():
    raw_payload = json.dumps({
        "type": "cartesian",
        "title": "y = x^2 + 2x - 1",
        "x_label": "x",
        "y_label": "y",
        "data": [
            {"x": -3, "y": 2},
            {"x": -2, "y": -1},
            {"x": -1, "y": -2},
            {"x": 0, "y": -1},
            {"x": 1, "y": 2},
            {"x": 2, "y": 7},
        ]
    })
    result_str = normalize_chart_content(raw_payload)
    result = json.loads(result_str)
    assert result["type"] == "cartesian"
    assert result["title"] == "y = x^2 + 2x - 1"
    assert len(result["data"]) == 6
    assert result["data"][0] == {"x": -3.0, "y": 2.0, "name": "(-3, 2)"}
    assert result["data"][2] == {"x": -1.0, "y": -2.0, "name": "(-1, -2)"}
    assert result["data"][5] == {"x": 2.0, "y": 7.0, "name": "(2, 7)"}

def test_normalize_scatter_chart():
    raw_payload = json.dumps({
        "type": "scatter",
        "title": "Experimental Data",
        "data": [{"x": 1.5, "y": 3.2}, {"x": -2.0, "y": 4.5}]
    })
    result = json.loads(normalize_chart_content(raw_payload))
    assert result["type"] == "scatter"
    assert len(result["data"]) == 2
    assert result["data"][0]["x"] == 1.5
    assert result["data"][1]["x"] == -2.0

def test_normalize_categorical_bar_and_pie():
    bar_payload = json.dumps({
        "type": "bar",
        "data": [{"name": "A", "value": 10}, {"name": "B", "value": 25}]
    })
    bar_res = json.loads(normalize_chart_content(bar_payload))
    assert bar_res["type"] == "bar"
    assert len(bar_res["data"]) == 2

    pie_payload = json.dumps({
        "type": "pie",
        "data": [{"name": "Slice 1", "value": 60}, {"name": "Slice 2", "value": 40}]
    })
    pie_res = json.loads(normalize_chart_content(pie_payload))
    assert pie_res["type"] == "pie"

def test_normalize_chart_type_aliases():
    # 'math' and 'coordinate' alias to 'cartesian'
    math_payload = json.dumps({
        "chart_type": "math",
        "data": [{"x": 0, "y": 0}, {"x": 1, "y": 1}]
    })
    res = json.loads(normalize_chart_content(math_payload))
    assert res["type"] == "cartesian"
