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
                    description="Level: 'confused', 'partial', 'confident', 'off_topic', 'ambiguous'."
                ),
                "perceived_state": types.Schema(
                    type=types.Type.STRING,
                    description="State: 'hesitant', 'curious', 'frustrated', 'engaged', 'lost'."
                ),
                "insight": types.Schema(
                    type=types.Type.STRING,
                    description="Summary of student core idea or difficulty."
                ),
                "detected_misconception": types.Schema(
                    type=types.Type.STRING,
                    description="Factual error or flawed reasoning. Empty if none."
                ),
                "recommended_pedagogy": types.Schema(
                    type=types.Type.STRING,
                    description="Strategy: 'clarify_missing_info', 'correct_misconception', 'analogy', 'visual_diagram', 'step_by_step', 'interactive_quiz'."
                ),
            },
            required=["student_understanding", "perceived_state", "insight", "detected_misconception", "recommended_pedagogy"]
        )
    )

