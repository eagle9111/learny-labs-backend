from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description=(
            "Read, search, and extract problems, text, and data from attached project documents, sheets, homework, or PDFs. "
            "If filename is omitted, it will automatically search or read across all available project documents."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "filename": types.Schema(
                    type=types.Type.STRING,
                    description="Optional filename from attached documents. If not specified or unsure, leave empty to read/search all project documents."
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
                    description="Optional keyword or problem topic to search for across the document pages."
                ),
            },
            required=[]
        )
    )
