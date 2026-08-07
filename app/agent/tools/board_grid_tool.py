from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="manage_board_grid",
        description="Control blackboard. action: 'add', 'remove', 'hide', 'restore', 'clear'.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                  type=types.Type.STRING,
                  description="Board operation to perform: 'add', 'remove', 'hide', 'restore', 'undo', 'redo', or 'clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Required for 'add'. The content payload: plain text, a mathematical formula, or a valid JSON string whose structure corresponds to the specified content_type."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Semantic type of the content being added: 'text', 'image', 'drawing', 'graph', 'formula', 'json_table', 'json_chart', 'json_quiz', or 'mermaid_diagram'."
                ),
                "priority": {
                  "type": "string",
                  "enum": ["high", "medium", "low"],
                  "description": "Visual priority weight on the board grid: 'high', 'medium', or 'low'."
                },
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Target item identifier. Required for 'remove', 'hide', and 'restore' operations. When omitted for 'restore', the most recently hidden item is restored."
                )
            },
            required=["action"]
        )
    )

