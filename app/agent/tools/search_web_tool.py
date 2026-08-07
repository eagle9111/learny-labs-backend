from google.genai import types

def get_search_web_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_web",
        description="Search web for facts.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Focused search query targeting the specific factual information needed."
                )
            },
            required=["query"]
        )
    )

