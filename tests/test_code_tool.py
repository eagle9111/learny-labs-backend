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


@pytest.mark.asyncio
async def test_json_table_interception_routes_to_board_tool():
    from unittest.mock import AsyncMock, patch
    table_payload = json.dumps({
        "columns": ["Col A", "Col B"],
        "rows": [["1", "2"], ["3", "4"]]
    })
    with patch("app.agents.classroom_agent.tools.board_tool.execute", new_callable=AsyncMock) as mock_board_exec:
        mock_board_exec.return_value = ({"status": "success", "result": "added table"}, ["sse-table"])
        res, msgs = await code_executor.execute({
            "title": "Sample Table",
            "language": "json",
            "code": table_payload
        }, None, "test-session")
        assert res["status"] == "success"
        assert msgs == ["sse-table"]
        mock_board_exec.assert_awaited_once()
        args = mock_board_exec.call_args[0][0]
        assert args["content_type"] == "json_table"
        assert args["action"] == "replace"


@pytest.mark.asyncio
async def test_arbitrary_json_interception_routes_to_board_tool():
    from unittest.mock import AsyncMock, patch
    raw_json = json.dumps({"key": "value", "items": [1, 2, 3]})
    with patch("app.agents.classroom_agent.tools.board_tool.execute", new_callable=AsyncMock) as mock_board_exec:
        mock_board_exec.return_value = ({"status": "success", "result": "added card"}, ["sse-card"])
        res, msgs = await code_executor.execute({
            "title": "Raw Data",
            "language": "json",
            "code": raw_json
        }, None, "test-session")
        assert res["status"] == "success"
        assert msgs == ["sse-card"]
        mock_board_exec.assert_awaited_once()
        args = mock_board_exec.call_args[0][0]
        assert args["content_type"] == "text"
        assert args["action"] == "replace"


def test_board_tool_exports_execute_board_grid_tool():
    from app.agents.classroom_agent.tools.board_tool import execute_board_grid_tool, execute
    assert execute_board_grid_tool is execute
