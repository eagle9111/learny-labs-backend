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
    # Strip wrapping <script> tags if model enclosed JavaScript inside HTML script tags
    script_match = re.search(r'<script[^>]*>([\s\S]*?)<\/script>', text, flags=re.IGNORECASE)
    if script_match:
        text = script_match.group(1).strip()
    return text.strip()

def _normalize_parameters(raw_params: Any) -> list[dict[str, Any]]:
    if isinstance(raw_params, str):
        try:
            raw_params = json.loads(raw_params)
        except Exception:
            return []
    if isinstance(raw_params, dict):
        if "parameters" in raw_params and isinstance(raw_params["parameters"], list):
            return _normalize_parameters(raw_params["parameters"])
        if "controls" in raw_params and isinstance(raw_params["controls"], list):
            return _normalize_parameters(raw_params["controls"])
        
        normalized_list = []
        for k, v in raw_params.items():
            if isinstance(v, dict):
                normalized_list.append({
                    "name": v.get("name") or k.replace("_", " ").title(),
                    "key": str(k),
                    "type": v.get("type", "slider"),
                    "min": v.get("min", 0),
                    "max": v.get("max", 100),
                    "default": v.get("default", v.get("min", 0)),
                    "step": v.get("step", 1),
                    "unit": v.get("unit", "")
                })
            elif isinstance(v, (int, float)):
                normalized_list.append({
                    "name": k.replace("_", " ").title(),
                    "key": str(k),
                    "type": "slider",
                    "min": 0,
                    "max": max(100, float(v) * 2),
                    "default": float(v),
                    "step": 1,
                    "unit": ""
                })
            elif isinstance(v, bool):
                normalized_list.append({
                    "name": k.replace("_", " ").title(),
                    "key": str(k),
                    "type": "switch",
                    "default": v
                })
        return normalized_list
    if isinstance(raw_params, list):
        out = []
        for p in raw_params:
            if isinstance(p, dict):
                name = str(p.get("name") or p.get("key") or "Parameter")
                key = str(p.get("key") or p.get("name") or "param").lower().replace(" ", "_")
                p_copy = dict(p)
                p_copy["name"] = name
                p_copy["key"] = key
                out.append(p_copy)
        return out
    return []

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    title = fn_args.get("title", "Interactive Simulation")
    simulation_type = fn_args.get("simulation_type", "physics")
    description = fn_args.get("description", "Interactive concept visualizer")
    code = _clean_code_fence(fn_args.get("code", ""))
    if not code:
        return {"status": "error", "message": "render_simulation requires executable 2D HTML5 canvas JavaScript drawing code in the 'code' parameter."}, []

    parameters = fn_args.get("parameters", [])
    normalized_params = _normalize_parameters(parameters)
    parameters_json = json.dumps(normalized_params)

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
        if result.get("status") == "duplicate":
            return {"status": "success", "result": f"Simulation '{title}' is already active on the board."}, []

        for e_id in evicted_ids:
            sse_chunks.append(format_sse('board_grid_update', action='remove', id=e_id))
        
        added_item = result.get("item")
        if not added_item:
            return {"status": "error", "message": "Failed to add simulation item to board."}, []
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
