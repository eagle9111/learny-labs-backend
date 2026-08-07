"""
Tutor Agent Tools Module
Assembles lean, non-overlapping function declarations for the Gemini Live Agent.
"""

from google.genai import types
from .board_grid_tool import get_board_grid_tool
from .student_intent_tool import get_student_intent_tool
from .search_image_tool import get_search_image_tool
from .search_web_tool import get_search_web_tool
from .render_diagram_tool import get_render_diagram_tool
from .read_document_tool import get_read_document_tool
from .read_board_item_tool import get_read_board_item_tool

def get_tutor_agent_tools() -> list[types.Tool]:
    """Returns clean, minimal list of core Gemini Tool definitions for live tutoring."""
    return [
        types.Tool(
            function_declarations=[
                get_student_intent_tool(),
                get_board_grid_tool(),
                get_search_image_tool(),
                get_search_web_tool(),
                get_render_diagram_tool(),
                get_read_document_tool(),
                get_read_board_item_tool()
            ]
        )
    ]

__all__ = [
    "get_tutor_agent_tools",
    "get_student_intent_tool",
    "get_board_grid_tool",
    "get_search_image_tool",
    "get_search_web_tool",
    "get_render_diagram_tool",
    "get_read_document_tool",
    "get_read_board_item_tool"
]
