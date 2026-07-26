from google.genai import types

def get_search_image_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_image",
        description="Searches for an educational image, diagram, illustration, or map and displays it directly on the classroom blackboard. Call this whenever an image or visual reference would help explain a concept.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="The search query for the image or diagram (e.g. 'human heart anatomy labeled', 'photosynthesis diagram', 'world map oceans', 'pythagorean theorem visual proof')."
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
