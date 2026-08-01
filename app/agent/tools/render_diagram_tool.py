from google.genai import types

def get_render_diagram_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_diagram_data",
        description="Instructs the frontend to visually render structured data (like charts, tables, or generic drawings) to the student. Use this when explaining concepts that are best understood visually instead of text. If the user asks for a visual you cannot support (like 3D models or animations), explain your limitations and either fallback to a mermaid_diagram, use the search_image tool, or explain it via text.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "format_type": types.Schema(
                    type=types.Type.STRING,
                    description="The type of visual to render. Must be one of: 'table', 'line_chart', 'bar_chart', 'pie_chart', 'mermaid_diagram'."
                ),
                "title": types.Schema(
                    type=types.Type.STRING,
                    description="A brief title or caption for the diagram."
                ),
                "data_payload": types.Schema(
                    type=types.Type.STRING,
                    description="The raw data payload. For tables/charts, provide a valid JSON string (e.g. array of objects). For mermaid_diagram, provide the raw Mermaid.js syntax string. IMPORTANT for Mermaid: Use true newlines (not spaces) to separate statements, and ALWAYS wrap node text containing special characters like +, -, or () in double quotes (e.g. A[\"Node (+)\"])."
                ),
            },
            required=["format_type", "title", "data_payload"]
        )
    )
