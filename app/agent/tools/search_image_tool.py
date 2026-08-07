from google.genai import types

def get_search_image_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_image",
        description="Search and display images on board.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Precise, contextually targeted search query to retrieve the most relevant visual for the current teaching moment."
                ),
                "description": types.Schema(
                    type=types.Type.STRING,
                    description="Brief caption explaining the pedagogical purpose of this image on the board."
                ),
                "priority": types.Schema(
                    type=types.Type.STRING,
                    description="Visual priority weight on the board grid: 'high', 'medium', or 'low'."
                ),
            },
            required=["query"]
        )
    )

