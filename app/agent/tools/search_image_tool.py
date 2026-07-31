from google.genai import types

def get_search_image_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_image",
        description="Searches for an image or visual reference and displays it directly on the classroom blackboard. Call this whenever a concept cannot be adequately explained or returned by pure text.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="A dynamic and highly relevant search query to fetch the exact visual needed to explain the current concept."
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
