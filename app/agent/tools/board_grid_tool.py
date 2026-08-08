from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="manage_board_grid",
        description="Control blackboard: add/remove/hide/restore/clear items.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                  type=types.Type.STRING,
                  description="'add','remove','hide','restore','undo','redo','clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Content for 'add': text, LaTeX, or JSON matching content_type."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="'text','image','drawing','graph','formula','json_table','json_chart','json_quiz','mermaid_diagram','simulation'."
                ),
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Target item ID for remove/hide/restore."
                )
            },
            required=["action"]
        )
    )

