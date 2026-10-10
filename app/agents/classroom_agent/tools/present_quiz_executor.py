import json
import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.tools import board_tool

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    """
    Executes present_quiz by formatting into canonical json_quiz and delegating to board_tool.
    """
    question = str(fn_args.get("question") or fn_args.get("prompt") or fn_args.get("text") or "").strip()
    raw_options = fn_args.get("options") or fn_args.get("choices") or []
    
    options: list[str] = []
    if isinstance(raw_options, list):
        for o in raw_options:
            if isinstance(o, dict):
                options.append(str(o.get("text") or o.get("value") or o.get("content") or "").strip())
            else:
                options.append(str(o).strip())
    elif isinstance(raw_options, dict):
        for k in sorted(raw_options.keys()):
            options.append(str(raw_options[k]).strip())

    if not question:
        return {"status": "error", "message": "question parameter is required for present_quiz"}, []
    if len(options) < 2:
        return {"status": "error", "message": "At least 2 options are required for present_quiz"}, []

    raw_idx = fn_args.get("correct_index", fn_args.get("correctIndex", 0))
    if isinstance(raw_idx, str):
        raw_idx = raw_idx.strip()
        if raw_idx.upper() in ["A", "B", "C", "D", "E"]:
            correct_idx = ord(raw_idx.upper()) - 65
        else:
            try:
                correct_idx = int(raw_idx)
            except ValueError:
                correct_idx = 0
    elif isinstance(raw_idx, int):
        correct_idx = raw_idx
    else:
        correct_idx = 0

    correct_idx = max(0, min(correct_idx, len(options) - 1))
    explanation = str(fn_args.get("explanation") or "").strip()

    quiz_payload = {
        "question": question,
        "options": options,
        "correct_index": correct_idx,
        "explanation": explanation
    }

    board_args = {
        "action": "replace",
        "content_type": "json_quiz",
        "title": "Practice Quiz",
        "content": json.dumps(quiz_payload, ensure_ascii=False)
    }

    logger.info(f"📝 [present_quiz] Mounting interactive quiz: Q: '{question[:60]}' ({len(options)} options)")
    return await board_tool.execute(board_args, db, session_id)
