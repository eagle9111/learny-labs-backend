from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="write_to_board_grid",
        description="Writes a structured note, formula, drawing description, or graph onto the classroom blackboard grid. Specify content, content_type, and priority level.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="The exact text, formula, or diagram content to write on the board."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Type of content: 'text', 'drawing', 'graph', or 'formula'. Drawings and graphs take larger grid space."
                ),
                "priority": types.Schema(
                  type=types.Type.STRING,
                  description="Priority of this item: 'high', 'medium', or 'low'. High priority items remain on the board longer during grid space eviction."
                ),
            },
            required=["content"]
        )
    )
