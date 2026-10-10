from google.genai import types

def get_read_document_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_project_document",
        description=(
            "Visually read problems, diagrams, tables, formulas, and data with cached Qwen Vision from attached project documents, sheets, homework, or PDFs. "
            "Preserves physical page numbers and visual layout. "
            "For a question without a page number, pass query and omit start_page: searches a cached visual map of ALL physical pages, then reads up to 3 matching originals. "
            "Reads 3 pages at a time by default to keep token usage lean. "
            "PAGE NAVIGATION & CONTINUATION: When the student asks to go to a specific page (e.g. 'go to page 18'), "
            "set start_page to that page number and end_page to start_page+2. "
            "When the student asks to continue (e.g. 'continue', 'next page', 'continue within the book'), "
            "keep start_page at the active page while finishing the current problem; advance only when the student asks for the next page or the current page is completed. DO NOT restart from Page 1! "
            "HONESTY MANDATE: If a problem or query is not found in the document, this tool returns 'not_found'. Tell the student honestly that it was not found instead of fabricating answers. "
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
                    description="End page number (1-indexed, inclusive). Defaults to start_page+2 to read 3 pages. For page navigation, set to start_page+2. Explicit reads are limited to 8 pages; omit start_page and pass query to search the entire visual page map."
                ),
                "query": types.Schema(
                    type=types.Type.STRING,
                    description="Optional keyword or problem topic to search for across the document pages. Leave empty when reading by page number."
                ),
                "force_vision": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="All page reads always use Qwen Vision with caching. Retained for compatibility."
                ),
            },
            required=[]
        )
    )
