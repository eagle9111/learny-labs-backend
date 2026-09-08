import pytest
import json
from app.agents.classroom_agent.tools import get_simulation_tool
from app.agents.classroom_agent.tools import simulation_executor

def test_simulation_tool_declaration():
    decl = get_simulation_tool()
    assert decl.name == "render_simulation"
    assert decl.parameters is not None
    assert decl.parameters.properties is not None
    assert "code" in decl.parameters.properties
    assert "parameters" in decl.parameters.properties

@pytest.mark.asyncio
async def test_simulation_executor_with_dynamic_controls():
    # 1. Test simulation with mixed controls (button, switch, radio, slider)
    params = [
        {"name": "Launch Rocket", "key": "launch", "type": "button"},
        {"name": "Enable Gravity", "key": "gravity", "type": "switch", "default": True},
        {"name": "Wave Type", "key": "wave_type", "type": "radio", "options": ["sine", "square"], "default": "sine"},
        {"name": "Speed", "key": "speed", "type": "slider", "min": 1, "max": 10, "default": 5, "step": 1}
    ]
    res, msgs = await simulation_executor.execute({
        "title": "Projectile Motion",
        "simulation_type": "physics",
        "description": "Interactive rocket launch",
        "code": "<script>ctx.arc(x, y, 5, 0, Math.PI * 2);</script>",
        "parameters": params
    }, None, "test-session")

    assert res["status"] == "success"
    assert len(msgs) > 0

    # Verify code was cleaned of <script> tags
    payload = json.loads(msgs[0].split("data: ")[1])
    sim_data = json.loads(payload["content"])
    assert "<script>" not in sim_data["code"]
    assert "ctx.arc" in sim_data["code"]
    
    parsed_params = json.loads(sim_data["parameters_json"])
    assert len(parsed_params) == 4
    assert parsed_params[0]["type"] == "button"
    assert parsed_params[1]["type"] == "switch"
    assert parsed_params[2]["type"] == "radio"
    assert parsed_params[3]["type"] == "slider"

@pytest.mark.asyncio
async def test_simulation_executor_visual_only():
    # 2. Test purely visual simulation with empty parameters
    res, msgs = await simulation_executor.execute({
        "title": "Solar System Orbit",
        "simulation_type": "astronomy",
        "description": "Visual planetary orbit",
        "code": "ctx.arc(width/2, height/2, 20, 0, Math.PI * 2);",
        "parameters": []
    }, None, "test-session")

    assert res["status"] == "success"
    payload = json.loads(msgs[0].split("data: ")[1])
    sim_data = json.loads(payload["content"])
    assert sim_data["parameters_json"] == "[]"
