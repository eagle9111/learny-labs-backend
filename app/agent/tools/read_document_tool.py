from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description="Reads the contents of a user-uploaded project document (e.g. PDF or text file). Call this tool when you need to read the specific details or questions inside a document to answer the user's prompt.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "filename": types.Schema(
                    type=types.Type.STRING,
                    description="The exact filename of the document to read, as provided in the ATTACHED DOCUMENTS section of your system instructions."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional. A specific keyword or question to extract if the document is very large (e.g. 'Question 3' or 'Summary'). If empty, reads the beginning of the document."
                ),
            },
            required=["filename"]
        )
    )
