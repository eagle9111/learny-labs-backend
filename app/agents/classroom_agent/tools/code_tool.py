from google.genai import types

def get_code_node_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_code_node",
        description=(
            "Displays an interactive code snippet on the student's blackboard. "
            "RUNNABLE LANGUAGES (student sees a green ▶ Run button): html, javascript, typescript, react, python. "
            "READ-ONLY VIEWER (NO Run button, NO execution — student can only read/copy): "
            "java, c, c++, c#, kotlin, swift, go, rust, bash, sql, json, css, xml, yaml, and all others. "
            "CRITICAL: For read-only languages, NEVER tell the student to 'click Run', 'press Run', or 'try running it'. "
            "Instead say 'look at the code', 'study this', or 'copy it to your own IDE/compiler'. "
            "RULES: Keep total code UNDER 50 lines. "
            "ONLY use this tool when the student EXPLICITLY asks to see code or the lesson is about programming. "
            "NO full page boilerplate for simple demos. Write clean, readable code."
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
