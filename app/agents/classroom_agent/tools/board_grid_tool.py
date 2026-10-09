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
                  description="'add', 'replace' (atomically wipes the board and displays the new card in one step), 'remove', 'hide', 'restore', 'undo', 'redo', 'clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Content for 'add' or 'replace': LaTeX/Markdown for 'text' (e.g. math exercises/formulas), image URL for 'image', pure Mermaid for 'mermaid_diagram', or JSON string for 'json_table'/'json_chart'/'json_quiz'."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Strict content type: 'mermaid_diagram','json_table','json_chart','json_quiz','code_node','text','formula','simulation','image','vocabulary','timeline','steps','concept_map'. Structured learning cards use a JSON string with title and entries, each entry containing label and detail strings."
                ),
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Target item ID for remove/hide/restore."
                )
            },
            required=["action"]
        )
    )

