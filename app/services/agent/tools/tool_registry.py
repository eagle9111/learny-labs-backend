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

    if fn_name == "manage_board_grid":
        return await board_tool.execute(fn_args, db, session_id)
    elif fn_name == "analyze_student_intent":
        return await intent_tool.execute(fn_args, db, session_id)
    elif fn_name == "search_image":
        return await image_tool.execute(fn_args, db, session_id)
    elif fn_name == "search_web":
        return await web_tool.execute(fn_args, db, session_id)
    elif fn_name == "render_diagram_data":
        return await render_diagram_tool.execute(fn_args, db, session_id)
    elif fn_name == "read_project_document":
        return await document_tool.execute(fn_args, db, session_id)
    
    logger.warning(f"Unknown tool called: {fn_name}")
    return {"status": "error", "message": "Unknown tool"}, []
