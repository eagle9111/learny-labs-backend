import logging
import hashlib
import json
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.tools import board_tool
from app.shared.tools import image_tool, web_tool, document_tool
logger = logging.getLogger(__name__)

import re

async def route_tool_call(fn_name: str, fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    # Truncate and scrub args for clean logging
    raw_args_str = str(fn_args or {})
    scrubbed_args = re.sub(r'\b(?:\d[ -]*?){13,16}\b|\b\d{3}[- ]?\d{2}[- ]?\d{4}\b', '[REDACTED PII]', raw_args_str)
    short_args = scrubbed_args[:140] + "..." if len(scrubbed_args) > 140 else scrubbed_args
    logger.info(f"🔧 [AI Tool Call] {fn_name}({short_args})")

    try:
        if fn_name == "manage_board_grid":
            res, msgs = await board_tool.execute(fn_args, db, session_id)
        elif fn_name == "render_code_node":
            from app.agents.classroom_agent.tools import code_executor
            res, msgs = await code_executor.execute(fn_args, db, session_id)
        elif fn_name == "render_simulation":
            from app.agents.classroom_agent.tools import simulation_executor
            res, msgs = await simulation_executor.execute(fn_args, db, session_id)
        elif fn_name == "search_image":
            res, msgs = await image_tool.execute(fn_args, db, session_id)
        elif fn_name == "search_web":
            res, msgs = await web_tool.execute(fn_args, db, session_id)
        elif fn_name == "read_project_document":
            res, msgs = await document_tool.execute(fn_args, db, session_id)
        elif fn_name == "read_board_item":
            from app.agents.classroom_agent.tools import read_board_item_executor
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
        error_msg = str(e)
        short_err = error_msg[:300] + "..." if len(error_msg) > 300 else error_msg
        logger.error(f"❌ [AI Tool Error] {fn_name} failed: {short_err}")
        return {"status": "error", "message": f"Tool execution failed: {short_err}"}, []
