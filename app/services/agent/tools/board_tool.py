import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.agent.streaming.sse_formatter import format_sse
from app.services.agent.session_archive_service import session_archive_service

from app.services.agent.board_manager_service import board_manager_service

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    action = fn_args.get("action", "add")
    sse_chunks = []

    if action == "clear":
        if db and session_id:
            await board_manager_service.clear_board(db, session_id)
        sse_chunks.append(format_sse('board_grid_update', action='clear'))
        return {"status": "success", "result": "Board cleared"}, sse_chunks

    elif action == "remove":
        item_id = fn_args.get("item_id")
        if not item_id:
            return {"status": "error", "message": "item_id required for remove action"}, sse_chunks
        if db and session_id:
            await board_manager_service.remove_item(db, session_id, item_id)
        sse_chunks.append(format_sse('board_grid_update', action='remove', id=item_id))
        return {"status": "success", "result": f"Removed item {item_id}"}, sse_chunks

    elif action == "add":
        content = fn_args.get("content", "")
        content_type = fn_args.get("content_type", "text")
        priority = fn_args.get("priority", "medium")

        if not content:
            return {"status": "error", "message": "content required for add action"}, sse_chunks

        if db and session_id:
            result, evicted_ids = await board_manager_service.add_item(db, session_id, content, content_type, priority)
            if result.get("status") == "duplicate":
                return {"status": "ignored", "result": "Item ignored, duplicate content already on board."}, sse_chunks
            
            # Emit remove events for evicted items due to limit
            for e_id in evicted_ids:
                sse_chunks.append(format_sse('board_grid_update', action='remove', id=e_id))
            
            added_item = result["item"]
            sse_chunks.append(format_sse('board_grid_update', action='add', id=added_item["id"], content=added_item["content"], content_type=added_item["content_type"], priority=added_item["priority"]))
            sse_chunks.append(format_sse('transcript', sender='ai', text=f'[BOARD ADD] {added_item["content"]} [/BOARD ADD]'))
            await session_archive_service.save_classroom_board_note(db, session_id, added_item["content"])
            return {"status": "success", "result": f"Added item to board with ID {added_item['id']}"}, sse_chunks
        
        # Fallback if no DB
        sse_chunks.append(format_sse('board_grid_update', action='add', content=content, content_type=content_type, priority=priority))
        return {"status": "success", "result": "Added to board (no DB)"}, sse_chunks

    return {"status": "error", "message": f"Unknown action: {action}"}, sse_chunks
