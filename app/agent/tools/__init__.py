"""
Tutor Agent Tools Module
Assembles lean, non-overlapping function declarations for the Gemini Live Agent.
"""

from google.genai import types
from .board_grid_tool import get_board_grid_tool
from .student_intent_tool import get_student_intent_tool
from .search_image_tool import get_search_image_tool
from .question_analyzer_tool import QUESTION_ANALYZER_TOOL_DECLARATION

def get_tutor_agent_tools() -> list[types.Tool]:
    """Returns clean, minimal list of 4 core Gemini Tool definitions for live tutoring."""
    return [
        types.Tool(
            function_declarations=[
                get_student_intent_tool(),
                get_board_grid_tool(),
                get_search_image_tool(),
                QUESTION_ANALYZER_TOOL_DECLARATION
            ]
        )
    ]

__all__ = [
    "get_tutor_agent_tools",
    "get_student_intent_tool",
    "get_board_grid_tool",
    "get_search_image_tool",
    "QUESTION_ANALYZER_TOOL_DECLARATION"
]
