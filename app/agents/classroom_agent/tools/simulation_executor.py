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
                    "options": v.get("options", []),
                    "unit": v.get("unit", "")
                })
            elif isinstance(v, (int, float)) and not isinstance(v, bool):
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
                key = str(p.get("key") or p.get("name") or "param").replace(" ", "_")
                p_type = str(p.get("type", "slider")).lower()
                if p_type in ("button", "action") and re.search(r'\b(generate|regenerate|spawn|create[-_\s]*new|randomize[-_\s]*new|new[-_\s]*model|new[-_\s]*scenario|new[-_\s]*items|new[-_\s]*system|new[-_\s]*problem|make[-_\s]*new|fetch[-_\s]*new|sample[-_\s]*new)\b', f"{name} {key}", re.I):
                    continue
                p_copy = dict(p)
                p_copy["name"] = name
                p_copy["key"] = key
                p_copy["type"] = p_type
                out.append(p_copy)
        return out
    return []

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    title = fn_args.get("title", "Interactive Simulation")
    simulation_type = fn_args.get("simulation_type", "physics")
    description = fn_args.get("description", "Interactive concept visualizer")
    code = _clean_code_fence(fn_args.get("code", ""))
    concept = str(fn_args.get("concept") or "").strip() or f"{title} {description}"

    if code.startswith("{") and code.endswith("}"):
        try:
            p_code = json.loads(code)
            if isinstance(p_code, dict) and p_code.get("code"):
                code = _clean_code_fence(p_code["code"])
                if p_code.get("title") and title == "Interactive Simulation":
                    title = p_code["title"]
                if p_code.get("description") and description == "Interactive concept visualizer":
                    description = p_code["description"]
        except Exception:
            pass

    if not code:
        return {"status": "error", "message": "Simulation code was not provided. Please provide JavaScript 2D canvas drawing code in 'code' parameter along with interactive parameters."}, []

    parameters = fn_args.get("parameters", [])
    normalized_params = _normalize_parameters(parameters)
    from app.shared.services.simulation_validation_service import validate_simulation, wrap_simulation_code
    code = wrap_simulation_code(code)
    validation_error = await validate_simulation(code, normalized_params)
    if validation_error:
        return {"status": "error", "message": validation_error + " Fix the code and resubmit."}, []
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
            db, session_id, content_str, "simulation", "high", status="working"
        )
        # Re-deliver an existing canvas too: persisted board visibility does not
        # prove that this browser has received/mounted the card.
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
            title=title,
            description=description,
            priority=added_item["priority"]
        ))
        if result.get("status") != "duplicate":
            await session_archive_service.save_classroom_board_note(db, session_id, f"Simulation: {title}")
        return {"status": "success", "result": f"Submitted simulation '{title}' with ID {added_item['id']}. Browser execution is unverified; do not claim it was tested."}, sse_chunks

    sse_chunks.append(format_sse('board_grid_update', action='add', content=content_str, content_type='simulation', priority='high', title=title, description=description))
    return {"status": "success", "result": f"Submitted simulation '{title}'. Browser execution is unverified; do not claim it was tested."}, sse_chunks
