from google.genai import types

def get_student_intent_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="analyze_student_intent",
        description="Analyzes the student's spoken prompt to evaluate their true level of comprehension, emotional state, detected misconceptions, and recommended teaching strategy.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "student_understanding": types.Schema(
                    type=types.Type.STRING,
                    description="Level of understanding: 'confused', 'partial', 'confident', 'off_topic', or 'ambiguous'."
                ),
                "perceived_state": types.Schema(
                    type=types.Type.STRING,
                    description="Perceived student emotional or engagement state: 'hesitant', 'curious', 'frustrated', 'engaged', or 'lost'."
                ),
                "insight": types.Schema(
                    type=types.Type.STRING,
                    description="Summary of the student's core idea or specific point of difficulty."
                ),
                "detected_misconception": types.Schema(
                    type=types.Type.STRING,
                    description="Identified mistake, flawed assumption, or incorrect premise in student's statement (or empty string if none)."
                ),
                "recommended_pedagogy": types.Schema(
                    type=types.Type.STRING,
                    description="Optimal teaching strategy: 'clarify_missing_info', 'correct_misconception', 'analogy', 'visual_diagram', 'step_by_step', or 'interactive_quiz'."
                ),
            },
            required=["student_understanding", "perceived_state", "insight"]
        )
    )
