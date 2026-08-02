from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description="Reads the contents of a user-uploaded project document (e.g. PDF or text file). Call this tool when you need to read specific pages or search keywords inside a document to answer the user's prompt.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "filename": types.Schema(
                    type=types.Type.STRING,
                    description="The exact filename of the document to read, as provided in the ATTACHED DOCUMENTS section of your system instructions."
                ),
                "start_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="Optional. 1-indexed page number to start reading from (default: 1)."
                ),
                "end_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="Optional. 1-indexed page number to end reading at (default: 5)."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional. Keyword search query across all pages of the document (e.g. 'Quadratic Formula' or 'Question 3'). If set, returns matching pages containing the keyword."
                ),
            },
            required=["filename"]
        )
    )
