import pytest
import json
from app.agents.classroom_agent.tools import get_code_node_tool
from app.agents.classroom_agent.tools import code_executor

def test_code_node_tool_declaration():
    decl = get_code_node_tool()
    assert decl.name == "render_code_node"
    assert decl.parameters is not None
    assert decl.parameters.properties is not None
    assert "code" in decl.parameters.properties
    assert "language" in decl.parameters.properties
    assert "title" in decl.parameters.properties

@pytest.mark.asyncio
async def test_code_node_executor_validation():
    # Empty code should return error
    res, msgs = await code_executor.execute({"title": "Test", "code": ""}, None, "test-session")
    assert res["status"] == "error"

    # Valid code without DB returns success
    res2, msgs2 = await code_executor.execute({
        "title": "HTML Preview",
        "language": "html",
        "code": "<h1>Hello World</h1>"
    }, None, "test-session")
    assert res2["status"] == "success"
    assert len(msgs2) > 0


@pytest.mark.asyncio
async def test_html_simulation_is_saved_as_simulation_and_committed():
    from unittest.mock import AsyncMock, patch
    db = AsyncMock()
    item = {'id':'saved-html','content':'{}','content_type':'simulation','priority':'high'}
    with patch.object(code_executor.board_manager_service,'add_item',new=AsyncMock(return_value=({'status':'added','item':item},[]))) as add, \
         patch.object(code_executor.session_archive_service,'save_classroom_board_note',new=AsyncMock()):
        result, events = await code_executor.execute({'title':'Wobble Sort Simulator','language':'html','code':'<canvas></canvas>'},db,'session')
    assert result['status'] == 'success'
    assert add.call_args.args[3] == 'simulation'
    assert json.loads(add.call_args.args[2])['render_format'] == 'html'
    db.commit.assert_awaited_once()
    assert json.loads(events[0].removeprefix('data: '))['content_type'] == 'simulation'
