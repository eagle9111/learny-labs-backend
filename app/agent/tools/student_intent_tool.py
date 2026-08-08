from google.genai import types

def get_student_intent_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="analyze_student_intent",
        description="Analyze student state on every turn.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "student_understanding": types.Schema(
                    type=types.Type.STRING,
                    description="'confused','partial','confident','off_topic','ambiguous'."
                ),
                "perceived_state": types.Schema(
                    type=types.Type.STRING,
                    description="'hesitant','curious','frustrated','engaged','lost'."
                ),
                "insight": types.Schema(
                    type=types.Type.STRING,
                    description="Student's core idea or difficulty."
                ),
                "detected_misconception": types.Schema(
                    type=types.Type.STRING,
                    description="Factual error or flawed reasoning, or empty."
                ),
                "recommended_pedagogy": types.Schema(
                    type=types.Type.STRING,
                    description="'clarify_missing_info','correct_misconception','analogy','visual_diagram','step_by_step','interactive_quiz'."
                ),
            },
            required=["student_understanding", "perceived_state", "insight", "detected_misconception", "recommended_pedagogy"]
        )
    )

