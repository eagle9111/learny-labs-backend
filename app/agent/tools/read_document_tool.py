from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description="Read content from an attached project document.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "filename": types.Schema(
                    type=types.Type.STRING,
                    description="Exact filename of the target document as listed in the session's attached documents section."
                ),
                "start_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="1-indexed starting page number for the read range. Defaults to 1 if omitted."
                ),
                "end_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="1-indexed ending page number for the read range. Defaults to 5 if omitted."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Keyword search query to locate specific content across all pages of the document. Returns matching pages when provided."
                ),
            },
            required=["filename"]
        )
    )

