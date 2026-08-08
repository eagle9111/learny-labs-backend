from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description="Read attached project document content.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "filename": types.Schema(
                    type=types.Type.STRING,
                    description="Exact filename from attached documents."
                ),
                "start_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="Start page (1-indexed, default 1)."
                ),
                "end_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="End page (1-indexed, default 5)."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Keyword search across document pages."
                ),
            },
            required=["filename"]
        )
    )

