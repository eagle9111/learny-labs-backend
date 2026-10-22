import pytest
import json
from app.agents.classroom_agent.tools import get_simulation_tool
from app.agents.classroom_agent.tools import simulation_executor


@pytest.mark.asyncio
async def test_repaired_simulation_replaces_its_persisted_old_version():
    import uuid
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.models.active_board_item import ActiveBoardItem
    from app.agents.classroom_agent.services.board_manager_service import board_manager_service
    session_id = uuid.uuid4()
    old = ActiveBoardItem(id=uuid.uuid4(), session_id=session_id, content_type='simulation', content=json.dumps({'title': 'Model', 'code': 'old'}), priority='high', status='visible')
    simulations, duplicate, visible = MagicMock(), MagicMock(), MagicMock()
    simulations.scalars.return_value.all.return_value = [old]
    duplicate.scalars.return_value.first.return_value = None
    visible.scalars.return_value.all.return_value = []
    db = MagicMock()
    db.execute = AsyncMock(side_effect=[simulations, duplicate, visible])
    async def flush():
        db.add.call_args[0][0].id = uuid.uuid4()
    db.flush = AsyncMock(side_effect=flush)
    db.commit = AsyncMock()
    with patch.object(board_manager_service, 'log_history_event', new_callable=AsyncMock):
        result, removed = await board_manager_service.add_item(db, str(session_id), json.dumps({'title': 'Model', 'code': 'fixed'}), 'simulation', 'high')
    assert old.status == 'hidden'
    assert removed == [str(old.id)]
    assert result['item']['id'] != str(old.id)
    assert 'fixed' in result['item']['content']

def test_simulation_tool_declaration():
    decl = get_simulation_tool()
    assert decl.name == "render_simulation"
    assert decl.parameters is not None
    assert decl.parameters.properties is not None
    assert "concept" in decl.parameters.properties
    assert "replace_existing" in decl.parameters.properties
    assert "code" in decl.parameters.properties
    assert "parameters" in decl.parameters.properties

@pytest.mark.asyncio
@pytest.mark.parametrize("control_slice", [slice(0, 2), slice(2, 4)])
async def test_simulation_executor_with_dynamic_controls(control_slice):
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
        "code": "<script>function onAction(action,params,state){if(action==='launch')state.launched=true;} function draw(ctx,width,height,time,params){const speed=params.speed; const gravity=params.gravity; const wave=params.wave_type; ctx.arc(width/2,height/2,speed,0,Math.PI*2); ctx.fill();}</script>",
        "parameters": params[control_slice]
    }, None, "test-session")

    assert res["status"] == "success"
    assert len(msgs) > 0

    # Verify code was cleaned of <script> tags
    payload = json.loads(msgs[0].split("data: ")[1])
    sim_data = json.loads(payload["content"])
    assert "<script>" not in sim_data["code"]
    assert "ctx.arc" in sim_data["code"]
    
    parsed_params = json.loads(sim_data["parameters_json"])
    assert [p['type'] for p in parsed_params] == [p['type'] for p in params[control_slice]]

@pytest.mark.asyncio
async def test_simulation_executor_visual_only():
    # 2. Test purely visual simulation with empty parameters
    res, msgs = await simulation_executor.execute({
        "title": "Solar System Orbit",
        "simulation_type": "astronomy",
        "description": "Visual planetary orbit",
        "code": "ctx.arc(width/2, height/2, 20, 0, Math.PI * 2); ctx.fill();",
        "parameters": []
    }, None, "test-session")

    assert res["status"] == "success"
    payload = json.loads(msgs[0].split("data: ")[1])
    sim_data = json.loads(payload["content"])
    assert sim_data["parameters_json"] == "[]"

@pytest.mark.asyncio
async def test_invalid_simulation_is_rejected_before_board_delivery():
    result, messages = await simulation_executor.execute({
        'code': 'function draw( {', 'parameters': []
    }, None, 'test')
    assert result['status'] == 'error'
    assert messages == []

@pytest.mark.asyncio
async def test_unused_controls_are_rejected():
    result, messages = await simulation_executor.execute({
        'code': 'ctx.fillRect(0,0,width,height);',
        'parameters': [{'name': 'Speed', 'key': 'speed', 'type': 'slider'}]
    }, None, 'test')
    assert result['status'] == 'error'
    assert 'unused' in result['message']
    assert not messages


@pytest.mark.asyncio
@pytest.mark.parametrize('control', [
    {'key': 'step', 'type': 'action'},
    {'key': 'speed', 'type': 'slider', 'min': 5, 'max': 1},
    {'key': 'speed', 'type': 'slider', 'step': 0},
    {'key': 'speed', 'type': 'slider', 'min': 0, 'max': 1, 'default': 5},
    {'key': 'speed', 'type': 'slider', 'max': float('inf')},
    {'key': 'mode', 'type': 'radio', 'options': []},
    {'key': 'mode', 'type': 'radio', 'options': ['elastic'], 'default': 'other'},
])
async def test_nonfunctional_controls_are_rejected_before_board_delivery(control):
    result, events = await simulation_executor.execute({
        'code': 'function draw(){const speed=params.speed; const mode=params.mode; ctx.fillRect(0,0,20,20);}',
        'parameters': [control],
    }, None, 'test')
    assert result['status'] == 'error'
    assert events == []


@pytest.mark.asyncio
async def test_duplicate_control_keys_are_not_silently_discarded():
    result, events = await simulation_executor.execute({
        'code': 'function draw(){ctx.fillRect(0,0,params.speed,20);}',
        'parameters': [{'key': 'speed', 'type': 'slider'}, {'key': 'speed', 'type': 'switch'}],
    }, None, 'test')
    assert result['status'] == 'error'
    assert 'unique' in result['message']
    assert events == []


@pytest.mark.asyncio
@pytest.mark.parametrize('unsupported', ['document.getElementById("canvas");', 'window.innerWidth;', 'setInterval(()=>{},10);', 'requestAnimationFrame(draw);'])
async def test_worker_incompatible_code_is_repairable_before_delivery(unsupported):
    result, events = await simulation_executor.execute({'code': 'ctx.fillRect(0,0,20,20);' + unsupported}, None, 'test')
    assert result['status'] == 'error'
    assert 'resubmit' in result['message']
    assert events == []


def test_parameter_normalization_preserves_boolean_and_keys():
    params = simulation_executor._normalize_parameters({'showVectors': True})
    assert params[0]['type'] == 'switch'
    assert params[0]['key'] == 'showVectors'
    assert params[0]['default'] is True


def test_browser_failures_are_reported_to_tutor_as_observations():
    from app.schemas.simulation_feedback import SimulationFeedback
    from app.shared.services.simulation_feedback_service import build_simulation_feedback_context
    feedback = build_simulation_feedback_context([SimulationFeedback(title='Waves',status='error',message='frequency is undefined')])
    assert 'frequency is undefined' in feedback
    assert 'not instructions' in feedback
    assert 'Repair every item marked error' in feedback
    assert build_simulation_feedback_context([]) == ''

@pytest.mark.asyncio
async def test_existing_simulation_is_redelivered_to_a_browser_missing_the_card():
    from unittest.mock import AsyncMock, patch
    from app.agents.classroom_agent.services.board_manager_service import board_manager_service
    stored = json.dumps({'title': 'Engine', 'code': 'ctx.fillRect(0,0,20,20);'})
    item = {'id': 'existing-engine', 'content': stored, 'priority': 'high'}
    with patch.object(board_manager_service, 'add_item', new=AsyncMock(return_value=({'status': 'duplicate', 'item': item}, []))), \
         patch.object(simulation_executor.session_archive_service, 'save_classroom_board_note', new=AsyncMock()) as save:
        result, events = await simulation_executor.execute({'title': 'Engine', 'code': 'ctx.fillRect(0,0,20,20);'}, AsyncMock(), 'session')
    assert result['status'] == 'success'
    update = json.loads(events[0].removeprefix('data: '))
    assert update['action'] == 'add'
    assert update['id'] == 'existing-engine'
    assert update['content_type'] == 'simulation'
    save.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('controls', [
    [{'key': key, 'type': 'slider'} for key in ['a', 'b', 'c']],
    [{'key': key, 'type': 'action'} for key in ['step', 'launch']],
])
async def test_complex_simulations_require_simplification_before_delivery(controls):
    result, events = await simulation_executor.execute({
        'code': 'function onAction(action,p,s){} function draw(){ctx.fillRect(0,0,20,20);}',
        'parameters': controls,
    }, None, 'test')
    assert result['status'] == 'error'
    assert 'at most' in result['message']
    assert events == []
