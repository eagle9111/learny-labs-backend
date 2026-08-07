import logging
import uuid
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.active_board_item import ActiveBoardItem

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    item_id = fn_args.get("item_id")
    
    if not item_id or not db or not session_id:
        return {"status": "error", "message": "Missing required item_id or context"}, []

    try:
        s_uuid = uuid.UUID(session_id)
        
        result = await db.execute(
            select(ActiveBoardItem).filter(
                ActiveBoardItem.id == item_id,
                ActiveBoardItem.session_id == s_uuid
            )
        )
        item = result.scalars().first()
        
        if not item:
            return {"status": "error", "message": f"Board item with ID '{item_id}' not found in this session."}, []

        return {
            "status": "success",
            "item_id": str(item.id),
            "content_type": item.content_type,
            "content": item.content
        }, []

    except Exception as e:
        logger.error(f"[ReadBoardItemExecutor] Error fetching item {item_id}: {e}")
        return {"status": "error", "message": str(e)}, []
