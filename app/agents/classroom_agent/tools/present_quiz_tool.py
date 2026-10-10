from google.genai import types

def get_present_quiz_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="present_quiz",
        description="Display an interactive multiple-choice quiz (MCQ) on the blackboard for the student to solve. Use this whenever quizzing, testing, or asking a multiple-choice diagnostic question.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "question": types.Schema(
                    type=types.Type.STRING,
                    description="The multiple-choice question stem or problem (supports LaTeX math, e.g. \\int u\\,dv = uv - \\int v\\,du)."
                ),
                "options": types.Schema(
                    type=types.Type.ARRAY,
                    items=types.Schema(type=types.Type.STRING),
                    description="List of 2 to 4 answer choices (e.g. ['Option A', 'Option B', 'Option C', 'Option D'])."
                ),
                "correct_index": types.Schema(
                    type=types.Type.INTEGER,
                    description="0-based index of the correct answer in options (0 for A, 1 for B, 2 for C, etc.)."
                ),
                "explanation": types.Schema(
                    type=types.Type.STRING,
                    description="Explanation revealed to the student once they submit their answer."
                )
            },
            required=["question", "options", "correct_index"]
        )
    )
