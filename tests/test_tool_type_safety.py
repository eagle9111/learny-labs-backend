import pytest
from google.genai import types
from app.core.llm.schemas import ToolDefinition, ToolFunction
from app.agents.classroom_agent.services.classroom_agent_service import (
    _filter_tool_declarations,
    _count_tools,
    _tools_to_definitions
)

def dummy_render_simulation():
    """Dummy simulation tool function"""
    pass

def dummy_manage_board_grid():
    """Dummy board tool function"""
    pass

def test_filter_tool_declarations_with_function_types():
    # When tools list contains raw Python functions (FunctionType)
    tools = [dummy_render_simulation, dummy_manage_board_grid]
    
    # Filtering out render_simulation should not raise AttributeError: 'function' object has no attribute 'function_declarations'
    filtered = _filter_tool_declarations(tools, {"dummy_render_simulation"})
    assert filtered == [dummy_manage_board_grid]

    # Filtering all tools
    empty = _filter_tool_declarations(tools, {"dummy_render_simulation", "dummy_manage_board_grid"})
    assert empty is None

def test_filter_tool_declarations_with_genai_types_tool():
    # When tools list contains google.genai.types.Tool objects
    tool_obj = types.Tool(
        function_declarations=[
            types.FunctionDeclaration(name="render_simulation"),
            types.FunctionDeclaration(name="manage_board_grid"),
        ]
    )
    tools = [tool_obj]
    
    filtered = _filter_tool_declarations(tools, {"render_simulation"})
    assert filtered is not None
    assert len(filtered) == 1
    decls = filtered[0].function_declarations
    assert len(decls) == 1
    assert decls[0].name == "manage_board_grid"

def test_count_tools_mixed_types():
    tool_obj = types.Tool(
        function_declarations=[
            types.FunctionDeclaration(name="manage_board_grid"),
            types.FunctionDeclaration(name="solve_problem"),
        ]
    )
    tools = [tool_obj, dummy_render_simulation]
    assert _count_tools(tools) == 3
    assert _count_tools([]) == 0
    assert _count_tools(None) == 0

def test_tools_to_definitions_with_function_type():
    tools = [dummy_render_simulation]
    defs = _tools_to_definitions(tools)
    assert defs is not None
    assert len(defs) == 1
    assert defs[0].function.name == "dummy_render_simulation"
