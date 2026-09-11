import json
import pytest
from app.agents.classroom_agent.services.board_content_normalizer import normalize_chart_content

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
