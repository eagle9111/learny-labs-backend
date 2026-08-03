from google.genai import types

def get_search_image_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_image",
        description="Searches for an image, photo, diagram, layout, or visual reference and displays it directly on the classroom blackboard. Call this ALWAYS when the student explicitly asks to see an image, visual, photo, layout, or diagram, or when a concept is best explained visually.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="A dynamic and highly relevant search query to fetch the exact visual requested or needed to explain the current concept."
                ),
                "description": types.Schema(
                    type=types.Type.STRING,
                    description="A brief description or caption explaining why this image is being shown on the board."
                ),
                "priority": types.Schema(
                    type=types.Type.STRING,
                    description="Priority of this visual item on the board grid: 'high', 'medium', or 'low'."
                ),
            },
            required=["query"]
        )
    )
