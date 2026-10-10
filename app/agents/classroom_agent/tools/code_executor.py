import json
import re
import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.agents.classroom_agent.services.session_archive_service import session_archive_service
from app.agents.classroom_agent.services.board_manager_service import board_manager_service

logger = logging.getLogger(__name__)

def _clean_code_fence(raw: str) -> str:
    text = (raw or "").strip()
    text = re.sub(r'^```[a-zA-Z0-9_-]*\s*', '', text, flags=re.IGNORECASE)
    text = re.sub(r'\s*```$', '', text)
    return text.strip()

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    title = fn_args.get("title", "Live Code Preview")
    language = (fn_args.get("language") or "html").lower()
    code = _clean_code_fence(fn_args.get("code") or "")
    css = _clean_code_fence(fn_args.get("css") or "")
    js = _clean_code_fence(fn_args.get("js") or "")
    description = fn_args.get("description", "Interactive code sandbox")
    editable = bool(fn_args.get("editable", True))

    if not code:
        return {"status": "error", "message": "render_code_node requires non-empty source code in the 'code' parameter."}, []

    # 1. Check if the code is actually an HTML quiz (as in Image 2)
    from app.agents.classroom_agent.services.board_content_normalizer import (
        extract_quiz_from_html,
        extract_first_json_object,
        extract_canonical_quiz,
        format_dict_to_markdown_card,
        format_nested_data_to_markdown,
    )
    html_quiz = extract_quiz_from_html(code)
    if html_quiz:
        from app.agents.classroom_agent.tools.present_quiz_executor import execute as execute_quiz
        logger.info(f"🧩 Intercepted HTML quiz in render_code_node; promoting to interactive json_quiz card.")
        return await execute_quiz(html_quiz, db, session_id)

    # 2. Check if language is JSON or code contains a JSON payload
    if language == "json" or code.startswith(("{", "[")):
        parsed = extract_first_json_object(code)
        if parsed is not None:
            # Check for quiz
            quiz = extract_canonical_quiz(parsed)
            if quiz:
                from app.agents.classroom_agent.tools.present_quiz_executor import execute as execute_quiz
                logger.info(f"🧩 Intercepted JSON quiz in render_code_node; promoting to interactive json_quiz card.")
                return await execute_quiz(quiz, db, session_id)
            
            # Check for table
            if isinstance(parsed, dict) and ("columns" in parsed or "headers" in parsed) and ("rows" in parsed or "data" in parsed):
                from app.agents.classroom_agent.tools.board_tool import execute as execute_board_grid_tool
                logger.info(f"📊 Intercepted JSON table in render_code_node; routing to json_table.")
                return await execute_board_grid_tool({"action": "replace", "content_type": "json_table", "title": title, "content": code}, db, session_id)
                
            # Arbitrary JSON: NEVER show raw JSON in a code box to the user!
            from app.agents.classroom_agent.tools.board_tool import execute as execute_board_grid_tool
            card_content = format_dict_to_markdown_card(parsed) if isinstance(parsed, dict) else format_nested_data_to_markdown(parsed)
            logger.info(f"📝 Intercepted arbitrary JSON in render_code_node; unpack to clean Markdown card.")
            return await execute_board_grid_tool({"action": "replace", "content_type": "text", "title": title, "content": card_content}, db, session_id)

    payload = {
        "title": title,
        "language": language,
        "code": code,
        "css": css,
        "js": js,
        "description": description,
        "editable": editable
    }
    from app.agents.classroom_agent.services.html_simulation_service import is_html_simulation
    simulation = is_html_simulation(payload)
    content_type = 'simulation' if simulation else 'code_node'
    if simulation:
        payload['render_format'] = 'html'
    content_str = json.dumps(payload)

    sse_chunks = []
    if db and session_id:
        result, evicted_ids = await board_manager_service.add_item(
            db, session_id, content_str, content_type, "high"
        )
        if result.get("status") == "duplicate":
            return {"status": "success", "result": f"Code node '{title}' is already active on the board."}, []

        for e_id in evicted_ids:
            sse_chunks.append(format_sse('board_grid_update', action='remove', id=e_id))
        
        await db.commit()
        added_item = result.get("item")
        if not added_item:
            return {"status": "error", "message": "Failed to add code node item to board."}, []

        sse_chunks.append(format_sse(
            'board_grid_update',
            action='add',
            id=added_item["id"],
            content=added_item["content"],
            content_type=content_type,
            priority=added_item["priority"]
        ))
        await session_archive_service.save_classroom_board_note(db, session_id, f"Code Node: {title}")
        return {"status": "success", "result": f"Rendered interactive code node '{title}' with ID {added_item['id']}"}, sse_chunks

    sse_chunks.append(format_sse('board_grid_update', action='add', content=content_str, content_type=content_type, priority='high'))
    return {"status": "success", "result": f"Rendered code node '{title}' (no DB)"}, sse_chunks
