"""
Classroom Agent Tools Module
Assembles lean, non-overlapping function declarations for the Gemini Live Agent.
"""

from google.genai import types
from app.agents.classroom_agent.tools.board_grid_tool import get_board_grid_tool
from app.agents.classroom_agent.tools.present_quiz_tool import get_present_quiz_tool
from app.agents.classroom_agent.tools.solve_problem_tool import get_solve_problem_tool
from app.agents.classroom_agent.tools.simulation_tool import get_simulation_tool
from app.agents.classroom_agent.tools.code_tool import get_code_node_tool
from app.agents.classroom_agent.tools.read_board_item_tool import get_read_board_item_tool
from app.agents.classroom_agent.tools.update_session_label_tool import get_update_session_label_tool
from app.agents.classroom_agent.tools.update_learning_goal_tool import get_update_learning_goal_tool
from app.shared.tools.search_image_tool import get_search_image_tool
from app.shared.tools.search_web_tool import get_search_web_tool
from app.shared.tools.read_document_tool import get_read_document_tool

def get_tutor_agent_tools(
    has_documents: bool = False,
    has_board_items: bool = False,
    exclude_simulation: bool = False
) -> list[types.Tool]:
    """Returns context-aware list of Gemini Tool definitions.
    Only includes tools that are usable in the current session context to save tokens.
    Excludes simulation tool when simulations are compiled in the background worker.
    """
    declarations = [
        get_board_grid_tool(),
        get_present_quiz_tool(),
        get_solve_problem_tool(),
        get_code_node_tool(),
        get_search_image_tool(),
        get_search_web_tool(),
        get_update_session_label_tool(),
        get_update_learning_goal_tool(),
    ]

    if not exclude_simulation:
        declarations.append(get_simulation_tool())

    if has_documents:
        declarations.append(get_read_document_tool())

    if has_board_items:
        declarations.append(get_read_board_item_tool())

    return [
        types.Tool(function_declarations=declarations)
    ]

__all__ = [
    "get_tutor_agent_tools",
    "get_board_grid_tool",
    "get_present_quiz_tool",
    "get_solve_problem_tool",
    "get_code_node_tool",
    "get_simulation_tool",
    "get_search_image_tool",
    "get_search_web_tool",
    "get_read_document_tool",
    "get_read_board_item_tool",
    "get_update_session_label_tool",
    "get_update_learning_goal_tool",
]
