from google.genai import types

def get_read_board_item_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="read_board_item",
        description="Fetch the full content of a board item. Use this if the board history indicates the content is hidden due to length.",
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "item_id": types.Schema(
                    type=types.Type.STRING,
                    description="The exact ID of the board item to read."
                ),
            },
            required=["item_id"]
        )
    )
