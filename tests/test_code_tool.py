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
