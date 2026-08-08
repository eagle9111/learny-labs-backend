from google.genai import types

def get_search_image_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_image",
        description="Search and display an image on board.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Image search query."
                ),
            },
            required=["query"]
        )
    )

