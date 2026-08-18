import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from app.shared.services.web_search_service import web_search_service
from app.agents.classroom_agent.services.streaming.sse_formatter import format_sse

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    query = fn_args.get("query", "")
    sse_chunks = []
    
    logger.info(f"[Agent Pipeline] [STEP Web Search] Query: '{query}'")
    
    if not query:
        return {"status": "error", "message": "Query string required"}, sse_chunks

    search_result = await web_search_service.search_text(query)
    
    sse_chunks.append(
        format_sse('agent_pipeline_log', step='web_search_exec', query=query, summary=search_result.get("summary", ""))
    )
    
    return {
        "status": "success",
        "query": query,
        "results": search_result.get("results", []),
        "summary": search_result.get("summary", "")
    }, sse_chunks
