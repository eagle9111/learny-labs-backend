from google.genai import types

def get_search_web_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="search_web",
        description="Searches the web for factual definitions, historical context, formulas, or verified reference details. Call this when you need accurate real-world facts to answer the student's question.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="The search query string to look up factual information."
                )
            },
            required=["query"]
        )
    )
