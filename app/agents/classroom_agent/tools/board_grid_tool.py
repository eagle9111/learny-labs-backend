from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="manage_board_grid",
        description="Control blackboard: add/remove/hide/restore/clear items. All structured visuals (tables, charts, quizzes, diagrams) MUST strictly adhere to their JSON or Mermaid syntax schemas.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                  type=types.Type.STRING,
                  description="'add','remove','hide','restore','undo','redo','clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Content for 'add': pure Mermaid code for 'mermaid_diagram', strict JSON object string for 'json_table'/'json_chart'/'json_quiz', or LaTeX/Markdown for 'text'."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Strict content type: 'mermaid_diagram','json_table','json_chart','json_quiz','code_node','text','formula','simulation','image'."
                ),
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Target item ID for remove/hide/restore."
                )
            },
            required=["action"]
        )
    )

