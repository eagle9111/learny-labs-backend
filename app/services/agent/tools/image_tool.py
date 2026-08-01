import logging
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.services.agent.image_search_service import image_search_service
from app.services.agent.session_archive_service import session_archive_service
from app.services.agent.streaming.sse_formatter import format_sse
from app.services.agent.hydration.config_resolver import resolve_tts_language

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    query = fn_args.get("query", "")
    desc = fn_args.get("description", "")
    priority = fn_args.get("priority", "high")
    sse_chunks = []
    
    logger.info(f"[Agent Pipeline] [STEP 3 Image Searched] Query: '{query}'")
    
    if query:
        try:
            # Reusing the resolver which already fetches the language or defaults to en-US
            # Note: image_search_service expects full language names (english, spanish) but handles mapping internally
            session_lang = "english" 
            if db and session_id:
                # To get language string explicitly instead of code:
                import uuid
                from app.models.session import Session as SessionModel
                s_uuid = uuid.UUID(session_id)
                result_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
                session_obj = result_sess.scalars().first()
                if session_obj and session_obj.project_id:
                    from app.models.project import Project
                    result_proj = await db.execute(select(Project).filter(Project.id == session_obj.project_id))
                    proj = result_proj.scalars().first()
                    if proj and proj.language:
                        session_lang = proj.language.value if hasattr(proj.language, 'value') else str(proj.language)
                    
            image_data = None
            last_err = None
            
            # Retry loop (up to 2 retries = 3 attempts total)
            for attempt in range(3):
                try:
                    image_data = await image_search_service.search_image(query, language=session_lang)
                    if image_data and image_data.get("image_url"):
                        break
                except Exception as e:
                    last_err = e
                    logger.warning(f"[Agent Pipeline] Image search attempt {attempt+1} failed: {e}")
            
            if not image_data or not image_data.get("image_url"):
                logger.error(f"[Agent Pipeline] All image search attempts failed. Last error: {last_err}")
                return {"status": "skipped", "message": "Image search failed due to limitations. Continue without an image."}, []

            img_url = image_data.get("image_url") or ""
            title_val = image_data.get("title")
            title = title_val if isinstance(title_val, str) else str(query)
            board_content = f"{desc}\n![{title}]({img_url})" if desc else f"![{title}]({img_url})"

            # Fetch image dimensions
            width, height = None, None
            if img_url:
                try:
                    import httpx
                    from PIL import Image
                    import io
                    async with httpx.AsyncClient(timeout=5.0) as http_client:
                        resp = await http_client.get(img_url)
                        resp.raise_for_status()
                        img = Image.open(io.BytesIO(resp.content))
                        width, height = str(img.width), str(img.height)
                except Exception as e:
                    logger.warning(f"[Agent Pipeline] Failed to fetch image dimensions for {img_url}: {e}")

            if db and session_id:
                from app.services.agent.board_manager_service import board_manager_service
                result, evicted_ids = await board_manager_service.add_item(db, session_id, board_content, "image", priority, width, height)
                
                if result.get("status") != "duplicate":
                    for e_id in evicted_ids:
                        sse_chunks.append(format_sse('board_grid_update', action='remove', id=e_id))
                    
                    added_item = result["item"]
                    sse_chunks.append(format_sse('board_grid_update', action='add', id=added_item["id"], content=added_item["content"], content_type=added_item["content_type"], priority=added_item["priority"], width=width, height=height, title=title, description=desc))
                    sse_chunks.append(format_sse('transcript', sender='ai', text=f'[BOARD ADD] {board_content} [/BOARD ADD]'))
                    await session_archive_service.save_classroom_board_note(db, session_id, board_content)
                    await session_archive_service.save_image_as_document(db, session_id, title, img_url)
            else:
                sse_chunks.append(format_sse('board_grid_update', action='add', content=img_url, content_type='image', priority=priority, title=title, description=desc, width=width, height=height))
                sse_chunks.append(format_sse('transcript', sender='ai', text=f'[BOARD ADD] {board_content} [/BOARD ADD]'))
                    
            return {"status": "success", "image_url": img_url, "title": title}, sse_chunks
        except Exception as e:
            logger.error(f"[ClassroomAgentService] search_image tool error: {e}")
            return {"status": "skipped", "message": "Image search skipped due to exception. Continue without an image."}, []

    return {"status": "error", "message": "No query provided"}, []
