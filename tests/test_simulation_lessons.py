import pytest
import json
from app.agents.classroom_agent.tools.simulation_executor import execute, _normalize_parameters
from app.shared.services.simulation_validation_service import validate_simulation, wrap_simulation_code


@pytest.mark.asyncio
async def test_preflight_compiles_lifecycle_without_persisting_a_draw_call():
    code = "function init(p,s){s.values=[1,2];} function draw(ctx,w,h,t,p,canvas,s,dt){ctx.fillText(s.values.join(','),20,20);}"
    assert wrap_simulation_code(code) == code
    assert await validate_simulation(code, []) is None


@pytest.mark.asyncio
async def test_direct_tutor_tool_executes_provided_simulation_code_without_override():
    result, events = await execute({
        "title": "Custom Wave Simulator",
        "description": "Visualizes transverse wave oscillations",
        "simulation_type": "physics",
        "code": "function draw(ctx,w,h,t,p,canvas,s,dt){ctx.fillRect(0,0,p.freq,10);}",
        "parameters": [
            {"name": "Frequency", "key": "freq", "type": "slider", "min": 1, "max": 10, "default": 2}
        ],
    }, None, "")
    assert result["status"] == "success"
    assert len(events) == 1
    assert "Custom Wave Simulator" in events[0]


@pytest.mark.asyncio
async def test_simulation_executor_rejects_missing_code():
    result, events = await execute({
        "title": "Empty Simulation",
        "code": "",
    }, None, "")
    assert result["status"] == "error"
    assert "Simulation code was not provided" in result["message"]


@pytest.mark.asyncio
async def test_generated_javascript_is_never_executed_on_backend(tmp_path):
    marker = tmp_path / 'must-not-exist'
    code = "process.getBuiltinModule('fs').writeFileSync(" + json.dumps(str(marker)) + ", 'executed'); ctx.fillRect(0,0,20,20);"
    assert await validate_simulation(code, []) is None
    assert not marker.exists()


@pytest.mark.asyncio
async def test_syntax_validation_fails_closed_without_node(monkeypatch):
    monkeypatch.setattr('app.shared.services.simulation_validation_service.shutil.which', lambda _: None)
    assert 'unavailable' in await validate_simulation('ctx.fillRect(0,0,20,20);', [])
