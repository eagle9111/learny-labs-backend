import logging
import uuid
import httpx
import io
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
from pypdf import PdfReader

logger = logging.getLogger(__name__)

async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    filename = fn_args.get("filename", "")
    query = fn_args.get("query", "")
    
    if not filename or not db or not session_id:
        return {"status": "error", "message": "Missing required filename or context"}, []

    try:
        s_uuid = uuid.UUID(session_id)
        result_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
        session_obj = result_sess.scalars().first()
        if not session_obj or not session_obj.project_id:
            return {"status": "error", "message": "Session or Project not found"}, []

        # Look up the document
        result_doc = await db.execute(select(ProjectDocument).filter(
            ProjectDocument.project_id == session_obj.project_id,
            ProjectDocument.filename.ilike(f"%{filename}%")
        ))
        doc = result_doc.scalars().first()

        if not doc or not getattr(doc, 'file_path'):
            return {"status": "error", "message": f"Document '{filename}' not found in project"}, []

        # If it's an image, tell the AI to use the board tool
        url = str(doc.file_path)
        lower_url = url.lower()
        if lower_url.endswith(('.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif')):
            width, height = None, None
            async with httpx.AsyncClient(timeout=10.0) as http_client:
                try:
                    from PIL import Image
                    resp = await http_client.get(url)
                    resp.raise_for_status()
                    img = Image.open(io.BytesIO(resp.content))
                    width, height = str(img.width), str(img.height)
                except Exception as e:
                    logger.warning(f"[Agent Pipeline] Failed to fetch image dimensions for {url}: {e}")

                return {
                    "status": "success",
                    "message": f"This is an image document. You cannot extract text from it. To show it to the student, use the 'manage_board_grid' tool with action='add', content='{url}', content_type='image', priority='high'. Use these dimensions if needed: width={width}, height={height}."
                }, []

        # Download the file into memory
        logger.info(f"[Agent Pipeline] [TOOL] Reading document: {filename} from {url}")
        async with httpx.AsyncClient(timeout=15.0) as http_client:
            resp = await http_client.get(url)
            resp.raise_for_status()
            doc_bytes = resp.content
            doc_text = resp.text

        # Extract text based on file type
        text_content = ""
        if lower_url.endswith('.pdf'):
            pdf_file = io.BytesIO(doc_bytes)
            reader = PdfReader(pdf_file)
            extracted_pages = []
            
            # Read first 10 pages maximum to avoid massive token usage
            max_pages = min(10, len(reader.pages))
            for i in range(max_pages):
                page = reader.pages[i]
                extracted_pages.append(page.extract_text() or "")
                
            text_content = "\n".join(extracted_pages)
            if len(reader.pages) > 10:
                text_content += f"\n\n... (Document truncated after 10 pages. Total pages: {len(reader.pages)})"
        else:
            # Assume text based
            text_content = doc_text
            
        # Truncate string if it's absurdly large (e.g. over 50,000 chars)
        if len(text_content) > 50000:
            text_content = text_content[:50000] + "\n... (Text truncated due to length constraints)"
            
        logger.info(f"[Agent Pipeline] Successfully extracted {len(text_content)} characters from {filename}")
        
        return {
            "status": "success",
            "content": text_content,
            "message": f"Successfully read {filename}. Use this context to answer the user."
        }, []

    except Exception as e:
        logger.error(f"[ClassroomAgentService] read_project_document tool error: {e}")
        return {"status": "error", "message": f"Failed to read document: {str(e)}"}, []
