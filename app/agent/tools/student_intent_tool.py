from google.genai import types

def get_student_intent_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="analyze_student_intent",
        description="Analyzes the student's spoken prompt to evaluate their true level of comprehension, emotional state, and core thought process.",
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
                    description="Summary of the student's core idea, misconception, or specific point of difficulty."
                ),
            },
            required=["student_understanding", "perceived_state", "insight"]
        )
    )
