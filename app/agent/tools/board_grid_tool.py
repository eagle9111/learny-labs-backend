from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="manage_board_grid",
        description="Manages the classroom blackboard grid and board memory. Actions: 'add' (new content), 'remove'/'hide' (soft-hide item), 'restore' (unhide/bring back previously removed item), 'undo' (undo previous board edit), 'redo' (redo undone edit), or 'clear' (hide all active items). Use 'restore' when student asks to bring back or re-see a removed diagram/note.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                  type=types.Type.STRING,
                  description="The action to perform: 'add', 'remove', 'hide', 'restore', 'undo', 'redo', or 'clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Required if action is 'add'. The exact text, formula, diagram content, OR stringified JSON. If content_type is 'json_table', provide a JSON string. If 'mermaid_diagram', provide raw Mermaid code with double-quoted nodes for special characters."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Type of content: 'text', 'image', 'drawing', 'graph', 'formula', 'json_table', 'json_chart', 'json_quiz', or 'mermaid_diagram'."
                ),
                "priority": {
                  "type": "string",
                  "enum": ["high", "medium", "low"],
                  "description": "Priority of this item: 'high', 'medium', or 'low'."
                },
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Optional/Required for 'remove', 'hide', or 'restore'. The unique ID of the item to target. If omitted for 'restore', the most recently hidden item will be restored."
                )
            },
            required=["action"]
        )
    )
