from google.genai import types

def get_render_diagram_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_diagram_data",
        description="Render chart/diagram.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "format_type": types.Schema(
                    type=types.Type.STRING,
                    description="'table','line_chart','bar_chart','pie_chart','mermaid_diagram'."
                ),
                "title": types.Schema(
                    type=types.Type.STRING,
                    description="Title or caption."
                ),
                "data_payload": types.Schema(
                    type=types.Type.STRING,
                    description="JSON string or Mermaid syntax matching format_type."
                ),
            },
            required=["format_type", "title", "data_payload"]
        )
    )

