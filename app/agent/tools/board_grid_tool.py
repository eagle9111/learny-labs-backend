from google.genai import types

def get_board_grid_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="manage_board_grid",
        description="Manages the classroom blackboard grid. You can 'add' new text/images, 'remove' specific items, or 'clear' the entire board.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "action": types.Schema(
                  type=types.Type.STRING,
                  description="The action to perform: 'add', 'remove', or 'clear'."
                ),
                "content": types.Schema(
                  type=types.Type.STRING,
                  description="Required if action is 'add'. The exact text, formula, or diagram content to write on the board."
                ),
                "content_type": types.Schema(
                  type=types.Type.STRING,
                  description="Type of content: 'text', 'image', 'drawing', 'graph', or 'formula'."
                ),
                "priority": types.Schema(
                  type=types.Type.STRING,
                  description="Priority of this item: 'high', 'medium', or 'low'. Low priority items are evicted first if board limit is reached."
                ),
                "item_id": types.Schema(
                  type=types.Type.STRING,
                  description="Required if action is 'remove'. The unique ID of the item to remove."
                )
            },
            required=["action"]
        )
    )
