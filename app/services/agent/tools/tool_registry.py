import logging
import hashlib
import json
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.services.agent.tools import board_tool, intent_tool, image_tool, web_tool, render_diagram_tool, document_tool
logger = logging.getLogger(__name__)

import re

async def route_tool_call(fn_name: str, fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    # PII Scrubbing for Logs
    safe_args = str(fn_args)
    safe_args = re.sub(r'\b(?:\d[ -]*?){13,16}\b|\b\d{3}[- ]?\d{2}[- ]?\d{4}\b', '[REDACTED PII]', safe_args)
    logger.info(f"[Agent Pipeline] [TOOL EXECUTION] Tool: '{fn_name}' | Args: {safe_args}")

    try:
        if fn_name == "manage_board_grid":
            res, msgs = await board_tool.execute(fn_args, db, session_id)
        elif fn_name == "analyze_student_intent":
            res, msgs = await intent_tool.execute(fn_args, db, session_id)
        elif fn_name == "search_image":
            res, msgs = await image_tool.execute(fn_args, db, session_id)
        elif fn_name == "search_web":
            res, msgs = await web_tool.execute(fn_args, db, session_id)
        elif fn_name == "render_diagram_data":
            res, msgs = await render_diagram_tool.execute(fn_args, db, session_id)
        elif fn_name == "read_project_document":
            res, msgs = await document_tool.execute(fn_args, db, session_id)
        elif fn_name == "read_board_item":
            from app.services.agent.tools import read_board_item_executor
            res, msgs = await read_board_item_executor.execute(fn_args, db, session_id)
        else:
            logger.warning(f"Unknown tool called: {fn_name}")
            return {"status": "error", "message": "Unknown tool"}, []

        # Sandbox payload size to prevent context bloat
        sanitized_res = {}
        for k, v in res.items():
            val_str = str(v)
            if len(val_str) > 3000:
                sanitized_res[k] = val_str[:3000] + "... [TRUNCATED FOR SIZE]"
            else:
                sanitized_res[k] = v
        return sanitized_res, msgs

    except Exception as e:
        logger.error(f"[Agent Pipeline] [TOOL EXECUTION] Error executing {fn_name}: {e}")
        error_msg = str(e)
        if len(error_msg) > 3000:
            error_msg = error_msg[:3000] + "... [TRUNCATED FOR SIZE]"
        return {"status": "error", "message": f"Tool execution failed: {error_msg}"}, []
