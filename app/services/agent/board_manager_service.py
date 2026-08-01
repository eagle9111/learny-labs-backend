import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete
from app.models.active_board_item import ActiveBoardItem

logger = logging.getLogger(__name__)

class BoardManagerService:
    async def add_item(self, db: AsyncSession, session_id: str, content: str, content_type: str, priority: str, width: str | None = None, height: str | None = None, max_limit: int = 5) -> tuple[dict, list[str]]:
        """
        Adds an item to the board. Handles deduplication and enforces max limits.
        Returns the created item dict or None if duplicated.
        Also returns a list of items that were evicted (if any) so the frontend can remove them.
        """
        s_uuid = uuid.UUID(session_id)
        
        # 1. Deduplication
        result = await db.execute(select(ActiveBoardItem).filter(
            ActiveBoardItem.session_id == s_uuid,
            ActiveBoardItem.content == content
        ))
        existing = result.scalars().first()
        
        if existing:
            logger.info(f"[BoardManager] Ignoring duplicate item addition")
            return {"status": "duplicate"}, []

        # 2. Add new item
        new_item = ActiveBoardItem(
            session_id=s_uuid,
            content_type=content_type,
            content=content,
            priority=priority,
            width=width,
            height=height
        )
        db.add(new_item)
        await db.flush() # flush to get the id
        
        added_data = {
            "id": str(new_item.id),
            "content": str(new_item.content),
            "content_type": str(new_item.content_type),
            "priority": str(new_item.priority),
            "width": str(new_item.width) if getattr(new_item, 'width') else None,
            "height": str(new_item.height) if getattr(new_item, 'height') else None
        }

        # 3. Enforce Limits
        result_active = await db.execute(select(ActiveBoardItem).filter(ActiveBoardItem.session_id == s_uuid))
        active_items = list(result_active.scalars().all())
        
        evicted_ids = []
        if len(active_items) > max_limit:
            # Sort items: low priority first, then oldest first
            priority_map = {"low": 0, "medium": 1, "high": 2}
            sorted_items = sorted(active_items, key=lambda x: (priority_map.get(str(getattr(x, 'priority', 'medium')), 1), getattr(x, 'created_at')))
            
            # Remove items until we are at the limit
            num_to_remove = len(active_items) - max_limit
            for i in range(num_to_remove):
                item_to_remove = sorted_items[i]
                if str(item_to_remove.id) == added_data["id"]:
                    # don't remove the one we just added, skip to next
                    continue
                evicted_ids.append(str(item_to_remove.id))
                await db.delete(item_to_remove)
                
        await db.commit()
        return {"status": "added", "item": added_data}, evicted_ids

    async def remove_item(self, db: AsyncSession, session_id: str, item_id: str) -> bool:
        """
        Removes a specific item by ID.
        """
        s_uuid = uuid.UUID(session_id)
        try:
            i_uuid = uuid.UUID(item_id)
            result = await db.execute(select(ActiveBoardItem).filter(
                ActiveBoardItem.session_id == s_uuid,
                ActiveBoardItem.id == i_uuid
            ))
            item = result.scalars().first()
            if item:
                await db.delete(item)
                await db.commit()
                return True
        except Exception as e:
            logger.warning(f"[BoardManager] Failed to remove item {item_id}: {e}")
        return False

    async def clear_board(self, db: AsyncSession, session_id: str) -> None:
        """
        Clears all active items for a session.
        """
        s_uuid = uuid.UUID(session_id)
        await db.execute(delete(ActiveBoardItem).filter(ActiveBoardItem.session_id == s_uuid))
        await db.commit()

board_manager_service = BoardManagerService()
