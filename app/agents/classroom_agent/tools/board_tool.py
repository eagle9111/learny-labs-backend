import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.agents.classroom_agent.services.session_archive_service import session_archive_service
from app.agents.classroom_agent.services.board_manager_service import board_manager_service

from app.agents.classroom_agent.services.board_content_normalizer import normalize_board_content

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    action = fn_args.get("action", "add")
    sse_chunks = []

    if action == "clear":
        if db and session_id:
            cleared_items = await board_manager_service.clear_board(db, session_id)
            for item in cleared_items:
                sse_chunks.append(format_sse('board_grid_update', action='remove', id=item["id"]))
        sse_chunks.append(format_sse('board_grid_update', action='clear'))
        return {"status": "success", "result": "Board cleared (items hidden)"}, sse_chunks

    elif action in ["remove", "hide"]:
        item_id = fn_args.get("item_id") or fn_args.get("id") or fn_args.get("board_item_id")
        if not item_id:
            return {"status": "error", "message": "item_id required for remove/hide action"}, sse_chunks
        if db and session_id:
            hidden_item = await board_manager_service.remove_item(db, session_id, item_id)
            if hidden_item:
                sse_chunks.append(format_sse('board_grid_update', action='remove', id=item_id))
                return {"status": "success", "result": f"Removed item {item_id}"}, sse_chunks
            return {"status": "error", "message": f"Item {item_id} not found"}, sse_chunks
        sse_chunks.append(format_sse('board_grid_update', action='remove', id=item_id))
        return {"status": "success", "result": f"Removed item {item_id} (no DB)"}, sse_chunks

    elif action == "restore":
        item_id = fn_args.get("item_id") or fn_args.get("id") or fn_args.get("board_item_id")
        if db and session_id:
            restored_item = await board_manager_service.restore_item(db, session_id, item_id)
            if restored_item:
                sse_chunks.append(format_sse(
                    'board_grid_update',
                    action='add',
                    id=restored_item["id"],
                    content=restored_item["content"],
                    content_type=restored_item["content_type"],
                    priority=restored_item.get("priority", "medium")
                ))
                return {"status": "success", "result": f"Restored item {restored_item['id']}", "item": restored_item}, sse_chunks
            return {"status": "error", "message": "No hidden item found to restore"}, sse_chunks
        return {"status": "error", "message": "DB session required for restore"}, sse_chunks

    elif action == "undo":
        if db and session_id:
            result = await board_manager_service.undo_action(db, session_id)
            if result:
                if result["status"] == "hidden":
                    sse_chunks.append(format_sse('board_grid_update', action='remove', id=result["id"]))
                else:
                    sse_chunks.append(format_sse(
                        'board_grid_update',
                        action='add',
                        id=result["id"],
                        content=result["content"],
                        content_type=result["content_type"],
                        priority=result.get("priority", "medium")
                    ))
                return {"status": "success", "result": f"Undid action for item {result['id']}", "item": result}, sse_chunks
            return {"status": "error", "message": "No action available to undo"}, sse_chunks
        return {"status": "error", "message": "DB session required for undo"}, sse_chunks

    elif action == "redo":
        if db and session_id:
            result = await board_manager_service.redo_action(db, session_id)
            if result:
                if result["status"] == "hidden":
                    sse_chunks.append(format_sse('board_grid_update', action='remove', id=result["id"]))
                else:
                    sse_chunks.append(format_sse(
                        'board_grid_update',
                        action='add',
                        id=result["id"],
                        content=result["content"],
                        content_type=result["content_type"],
                        priority=result.get("priority", "medium")
                    ))
                return {"status": "success", "result": f"Redid action for item {result['id']}", "item": result}, sse_chunks
            return {"status": "error", "message": "No action available to redo"}, sse_chunks
        return {"status": "error", "message": "DB session required for redo"}, sse_chunks

    elif action in ["add", "replace"]:
        raw_content = fn_args.get("content", "")
        raw_content_type = fn_args.get("content_type", "text")
        priority = fn_args.get("priority", "medium")
        clear_prev = (action == "replace") or bool(fn_args.get("clear_previous", False))

        if not raw_content:
            return {"status": "error", "message": "content required for add/replace action"}, sse_chunks

        try:
            content_type, content = normalize_board_content(raw_content_type, raw_content)
        except ValueError as error:
            return {"status": "error", "message": f"{error} Repair the chart data and resubmit; no board changes were made."}, []

        if db and session_id:
            if clear_prev:
                cleared_items = await board_manager_service.clear_board(db, session_id)
                for item in cleared_items:
                    sse_chunks.append(format_sse('board_grid_update', action='remove', id=item["id"]))
                sse_chunks.append(format_sse('board_grid_update', action='clear'))

            result, evicted_ids = await board_manager_service.add_item(db, session_id, content, content_type, priority)
            if result.get("status") == "duplicate":
                return {"status": "ignored", "result": "Item ignored, duplicate content already on board."}, sse_chunks
            
            # Emit remove events for evicted items due to limit
            for e_id in evicted_ids:
                sse_chunks.append(format_sse('board_grid_update', action='remove', id=e_id))
            
            added_item = result["item"]
            sse_chunks.append(format_sse('board_grid_update', action='add', id=added_item["id"], content=added_item["content"], content_type=added_item["content_type"], priority=added_item["priority"]))
            await session_archive_service.save_classroom_board_note(db, session_id, added_item["content"])
            return {"status": "success", "item": added_item, "result": f"Added item to board with ID {added_item['id']}" + (" (board wiped)" if clear_prev else "")}, sse_chunks
        
        # Fallback if no DB
        if clear_prev:
            sse_chunks.append(format_sse('board_grid_update', action='clear'))
        sse_chunks.append(format_sse('board_grid_update', action='add', content=content, content_type=content_type, priority=priority))
        return {"status": "success", "result": "Added to board (no DB)"}, sse_chunks

    return {"status": "error", "message": f"Unknown action: {action}"}, sse_chunks


# Alias for compatibility with external references
execute_board_grid_tool = execute
