from google.genai import types


def get_update_session_label_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="update_session_label",
        description=(
            "Rename the current session's display title/name shown in the sidebar list (session.name). "
            "Call ONLY when the student specifically asks to rename the session title. "
            "DO NOT call this tool when the student wants to change the learning goal, educational aim, or subject of the session! "
            "To change the session aim or learning goal, you must use update_learning_goal after asking permission."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "label": types.Schema(
                    type=types.Type.STRING,
                    description="New short, human-friendly session label (max 80 characters)."
                ),
            },
            required=["label"]
        )
    )
