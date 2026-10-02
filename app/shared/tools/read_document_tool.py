from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description=(
            "Read, search, and extract text, problems, diagrams, and data from attached project documents, sheets, homework, or PDFs. "
            "Features intelligent scanning: automatically detects substantive educational pages, preserves diagrams and image-based pages, "
            "and skips blank pages, copyright notices, and off-topic content. When pages are skipped, explains reasons transparently. "
            "Reads 3 pages at a time by default to keep token usage lean. "
            "PAGE NAVIGATION & CONTINUATION: When the student asks to go to a specific page (e.g. 'go to page 18'), "
            "set start_page to that page number and end_page to start_page+2. "
            "When the student asks to continue (e.g. 'continue', 'next page', 'continue within the book'), "
            "leave start_page empty or set it to current_page+1 to advance seamlessly. DO NOT restart from Page 1! "
            "Display the page image on the board using manage_board_grid with content_type='image' ONLY IF the document strictly matches the subject and exercise currently under discussion. "
            "When multiple documents are attached, always pass the specific filename to read the relevant document."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "filename": types.Schema(
                    type=types.Type.STRING,
                    description="The specific filename from attached documents (e.g. 'math_worksheet.png'). In multi-document projects, ALWAYS provide the filename matching the active subject to prevent mixing unrelated files."
                ),
                "start_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="Start page number (1-indexed). If omitted, automatically resumes from the current active/last studied page (e.g. Page 17). Use to navigate to a specific page or continue forward."
                ),
                "end_page": types.Schema(
                    type=types.Type.INTEGER,
                    description="End page number (1-indexed, inclusive). Defaults to start_page+2 to read 3 pages. For page navigation, set to start_page+2. For full document scan, use a higher value."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional keyword or problem topic to search for across the document pages. Leave empty when reading by page number."
                ),
                "force_vision": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Set to true to perform a full visual scan of the page image via DeepSeek/Gemini Vision. Use when pages have complex columns, tables, formulas, or if the student says a problem was misread."
                ),
            },
            required=[]
        )
    )
