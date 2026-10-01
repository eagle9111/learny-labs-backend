from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description=(
            "Read, search, and extract text, problems, and data from attached project documents, sheets, homework, or PDFs. "
            "Reads 3 pages at a time by default to keep token usage lean. "
            "PAGE NAVIGATION: When the student says 'go to page 4', 'start from page 10', 'let's do page 7', or similar, "
            "set start_page to that page number and end_page to start_page+2 (e.g. start_page=4, end_page=6). "
            "Always display the page image on the board after reading using manage_board_grid with content_type='image'. "
            "If filename is omitted, it automatically reads across all available project documents."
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
                    description="Start page number (1-indexed). Use when the student asks to go to a specific page. Example: if student says 'go to page 4', set start_page=4."
                ),
                "end_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="End page number (1-indexed, inclusive). Defaults to start_page+2 to read 3 pages. For page navigation, set to start_page+2. For full document scan, use a higher value."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional keyword or problem topic to search for across the document pages. Leave empty when reading by page number."
                ),
            },
            required=[]
        )
    )
