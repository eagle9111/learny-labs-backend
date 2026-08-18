import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    format_type = fn_args.get("format_type")
    title = fn_args.get("title", "")
    data_payload = fn_args.get("data_payload", "")
    
    sse_chunks = []
    
    if format_type and data_payload:
        logger.info(f"[Agent Pipeline] [TOOL] Rendering Diagram '{title}' of type {format_type}")
        
        # Dispatch the render event to the frontend
        sse_chunks.append(
            format_sse('render_diagram', format_type=format_type, title=title, data_payload=data_payload)
        )
        
        # Provide a transcript message so the student knows the AI rendered it
        sse_chunks.append(
            format_sse('transcript', sender='ai', text=f'[Visual Rendered: {title} ({format_type})]')
        )
            
        return {"status": "success", "result": f"Successfully rendered {format_type} '{title}' to the student's screen."}, sse_chunks

    return {"status": "error", "message": "Missing required format_type or data_payload"}, sse_chunks
