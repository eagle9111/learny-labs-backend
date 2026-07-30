"""
Question Analyzer Tool for Gemini Live Agent
Exposes function call declaration for recording the analyzed scope (Subject, Grade Level, Learning Objectives) of the session.
"""

from google.genai import types

QUESTION_ANALYZER_TOOL_DECLARATION = types.FunctionDeclaration(
    name="record_question_analysis",
    description="Records and updates the session scope table with the determined subject, grade level, and curriculum.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "subject": types.Schema(
                type=types.Type.STRING,
                description="The academic subject (e.g. Mathematics, Calculus, Organic Chemistry, World History)."
            ),
            "grade_level": types.Schema(
                type=types.Type.STRING,
                description="The student's grade level. Must be one of: Grade 1, Grade 2, ..., Grade 12, University, Institute."
            ),
            "curriculum": types.Schema(
                type=types.Type.STRING,
                description="The curriculum country/framework. Must be a valid lowercase country code or name (e.g. saudi, egyptian, emirati, american, british, general, or ISO 2-letter code like us, sa, eg, ae, gb, fr, de, etc.)."
            )
        }
    )
)
