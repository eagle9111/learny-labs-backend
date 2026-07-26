"""
Question Analyzer Tool for Gemini Live Agent
Exposes function call declaration for recording the analyzed scope (Subject, Grade Level, Learning Objectives) of the session.
"""

from google.genai import types

QUESTION_ANALYZER_TOOL_DECLARATION = types.FunctionDeclaration(
    name="record_question_analysis",
    description="Records and updates the session scope table with the determined subject, grade level, curriculum, and main learning objectives.",
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "subject": types.Schema(
                type=types.Type.STRING,
                description="The academic subject. MUST be one of: reading, writing, spelling, social_studies, art, math, science, physics, chemistry, biology, history, geography, english, arabic, computer_science, calculus, linear_algebra, mechanics, thermodynamics, organic_chemistry, biochemistry, economics, psychology, literature, medicine, engineering, vocational_training, accounting, business_administration, marketing, web_development, programming, other, general."
            ),
            "grade_level": types.Schema(
                type=types.Type.STRING,
                description="The student's grade level. MUST be one of: elementary, middle_school, high_school, institute, university."
            ),
            "curriculum": types.Schema(
                type=types.Type.STRING,
                description="The curriculum country/framework. MUST be one of: saudi, egyptian, emirati, american, british, general."
            ),
            "learning_objectives": types.Schema(
                type=types.Type.STRING,
                description="The main learning objectives or topics for this session."
            )
        }
    )
)
