from google.genai import types


def get_update_learning_goal_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="update_learning_goal",
        description=(
            "Update the session's official learning goal / educational aim (session.learning_goal) "
            "and synchronously update the session's display title (session.name). "
            "CRITICAL MANDATE: You MUST ask the user for explicit permission first before invoking this tool! "
            "When the student clarifies or expresses interest in changing the aim or topic of the session, ask them: "
            "'Would you like me to update our session aim and title to [New Aim/Topic]? Please confirm to proceed.' "
            "ONLY invoke this tool once the student explicitly approves or confirms. "
            "This updates both the educational learning goal and the session title cleanly."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "new_learning_goal": types.Schema(
                    type=types.Type.STRING,
                    description="The new learning goal or educational aim for the session."
                ),
                "new_session_title": types.Schema(
                    type=types.Type.STRING,
                    description="Optional concise title for the session (max 60 characters) to keep the sidebar list clean. If omitted, a clean title is derived from the new learning goal."
                ),
                "user_confirmed": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Set to True ONLY if the student explicitly gave permission/confirmation to change the aim and title."
                ),
            },
            required=["new_learning_goal", "user_confirmed"]
        )
    )
