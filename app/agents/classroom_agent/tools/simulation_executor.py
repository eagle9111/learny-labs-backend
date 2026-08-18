import json
import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse
from app.agents.classroom_agent.services.session_archive_service import session_archive_service
from app.agents.classroom_agent.services.board_manager_service import board_manager_service

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    title = fn_args.get("title", "Interactive Simulation")
    simulation_type = fn_args.get("simulation_type", "physics")
    description = fn_args.get("description", "Interactive concept visualizer")
    code = fn_args.get("code", "")
    parameters = fn_args.get("parameters", [])
    
    # If parameters is a string (legacy/fallback), try to parse it, otherwise use it directly if it's already a list
    parameters_json = "[]"
    if isinstance(parameters, list):
        parameters_json = json.dumps(parameters)
    elif isinstance(parameters, str):
        parameters_json = parameters

    payload = {
        "title": title,
        "simulation_type": simulation_type,
        "description": description,
        "code": code,
        "parameters_json": parameters_json
    }
    content_str = json.dumps(payload)

    sse_chunks = []
    if db and session_id:
        result, evicted_ids = await board_manager_service.add_item(
            db, session_id, content_str, "simulation", "high"
        )
        for e_id in evicted_ids:
            sse_chunks.append(format_sse('board_grid_update', action='remove', id=e_id))
        
        added_item = result["item"]
        sse_chunks.append(format_sse(
            'board_grid_update',
            action='add',
            id=added_item["id"],
            content=added_item["content"],
            content_type='simulation',
            priority=added_item["priority"]
        ))
        sse_chunks.append(format_sse('transcript', sender='ai', text=f'[SIMULATION CREATED] Launched: {title} [/SIMULATION CREATED]'))
        await session_archive_service.save_classroom_board_note(db, session_id, f"Simulation: {title}")
        return {"status": "success", "result": f"Rendered simulation '{title}' with ID {added_item['id']}"}, sse_chunks

    sse_chunks.append(format_sse('board_grid_update', action='add', content=content_str, content_type='simulation', priority='high'))
    return {"status": "success", "result": f"Rendered simulation '{title}' (no DB)"}, sse_chunks
