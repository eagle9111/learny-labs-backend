from google.genai import types

def get_code_node_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_code_node",
        description=(
            "Displays a MINIMAL interactive code snippet on the student's blackboard. "
            "RULES: 1) ONLY use plain HTML, CSS, and JavaScript — NO frameworks, NO libraries. "
            "2) Keep total code UNDER 50 lines — write the SMALLEST possible snippet that demonstrates the concept. "
            "3) NO full page boilerplate (<!DOCTYPE>, <html>, <head>) for simple demos — only include if truly needed for a web preview. "
            "4) ONLY use this tool when the student EXPLICITLY asks to see code or the lesson is specifically about programming/web development. "
            "5) For non-coding lessons, prefer text board items, diagrams, or charts instead. "
            "6) Write clean, readable code with NO unnecessary comments or decorations."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "title": types.Schema(
                    type=types.Type.STRING,
                    description="Clear, descriptive title for the code component (e.g., 'Live HTML Pancake Recipe Preview')."
                ),
                "language": types.Schema(
                    type=types.Type.STRING,
                    description="Programming/markup language: 'html', 'javascript', 'python', 'typescript', 'css', 'react', 'sql', 'json'."
                ),
                "code": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "The primary source code to display and execute. "
                        "For HTML previews: provide the complete HTML markup (e.g. <!DOCTYPE html><html>...</html>). "
                        "For JS/Python/other: provide clean standard code."
                    )
                ),
                "css": types.Schema(
                    type=types.Type.STRING,
                    description="Optional custom CSS styling to attach to the live HTML preview."
                ),
                "js": types.Schema(
                    type=types.Type.STRING,
                    description="Optional interactive JavaScript script to attach to the live HTML preview."
                ),
                "description": types.Schema(
                    type=types.Type.STRING,
                    description="Brief explanation of how this code works and what the student should observe in the live preview."
                ),
                "editable": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Whether the student can edit the code live in their sandbox (defaults to true)."
                )
            },
            required=["title", "language", "code"]
        )
    )
