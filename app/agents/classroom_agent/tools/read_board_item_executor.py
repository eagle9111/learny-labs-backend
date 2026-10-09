import logging
import uuid
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.active_board_item import ActiveBoardItem

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    item_id = fn_args.get("item_id") or fn_args.get("id") or fn_args.get("board_item_id")
    
    if not item_id or not db or not session_id:
        return {"status": "error", "message": "Missing required item_id or context"}, []

    try:
        s_uuid = uuid.UUID(str(session_id))
        try:
            target_uuid = uuid.UUID(str(item_id).strip())
        except (ValueError, TypeError):
            return {"status": "error", "message": f"Invalid board item UUID '{item_id}'"}, []
        
        result = await db.execute(
            select(ActiveBoardItem).filter(
                ActiveBoardItem.id == target_uuid,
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
