from google.genai import types

def get_render_diagram_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_diagram_data",
        description="Render chart/diagram outside board.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "format_type": types.Schema(
                    type=types.Type.STRING,
                    description="Visual format to render: 'table', 'line_chart', 'bar_chart', 'pie_chart', or 'mermaid_diagram'."
                ),
                "title": types.Schema(
                    type=types.Type.STRING,
                    description="Brief descriptive title or caption for the rendered visual."
                ),
                "data_payload": types.Schema(
                    type=types.Type.STRING,
                    description="Data payload as a string. For tables and charts, provide a valid JSON string matching the format_type schema. For mermaid_diagram, provide raw Mermaid.js syntax with proper newline separation and double-quoted node labels for any special characters."
                ),
            },
            required=["format_type", "title", "data_payload"]
        )
    )

