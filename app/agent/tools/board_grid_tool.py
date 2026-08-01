from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="manage_board_grid",
        description="Manages the classroom blackboard grid. You can 'add' new text/images, 'remove' specific items, or 'clear' the entire board.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                  type=types.Type.STRING,
                  description="The action to perform: 'add', 'remove', or 'clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Required if action is 'add'. The exact text, formula, diagram content, OR stringified JSON. If content_type is 'json_table', provide a JSON string. If 'mermaid_diagram', provide the raw Mermaid code. IMPORTANT for Mermaid: Use true newlines (not spaces) to separate statements, and ALWAYS wrap node text containing special characters like +, -, or () in double quotes (e.g. A[\"Node (+)\"])."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Type of content: 'text', 'image', 'drawing', 'graph', 'formula', 'json_table', 'json_chart', or 'mermaid_diagram'."
                ),
                "priority": {
                  "type": "string",
                  "enum": ["high", "medium", "low"],
                  "description": "Priority of this item: 'high', 'medium', or 'low'. Helps frontend organize the layout."
                },
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Required if action is 'remove'. The unique ID of the item to remove."
                )
            },
            required=["action"]
        )
    )
