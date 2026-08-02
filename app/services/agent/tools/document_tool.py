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

        url = str(doc.file_path)
        lower_url = url.lower()

        # Download the file into memory
        logger.info(f"[Agent Pipeline] [TOOL] Reading document: {filename} from {url}")
        async with httpx.AsyncClient(timeout=20.0) as http_client:
            resp = await http_client.get(url)
            resp.raise_for_status()
            doc_bytes = resp.content
            doc_text = resp.text

        text_content = ""

        # Image documents: perform Gemini Vision OCR to transcribe math problems and text
        if lower_url.endswith(('.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif')):
            mime_type = "image/png"
            if lower_url.endswith(('.jpg', '.jpeg')):
                mime_type = "image/jpeg"
            elif lower_url.endswith('.webp'):
                mime_type = "image/webp"
            elif lower_url.endswith('.gif'):
                mime_type = "image/gif"
            elif lower_url.endswith('.svg'):
                mime_type = "image/svg+xml"

            from app.core.llm_client import get_llm_client
            from app.core.config import get_settings
            from app.services.agent.llm_resilience_service import llm_resilience_service
            from google.genai import types

            client = get_llm_client()
            settings = get_settings()
            ocr_prompt = (
                "You are an expert document OCR engine. Transcribe and describe all text, math equations, "
                "problems, headers, tables, and questions from this document image in exact, structured detail line by line."
            )
            
            image_part = types.Part.from_bytes(data=doc_bytes, mime_type=mime_type)
            
            try:
                ocr_response = await llm_resilience_service.generate_content_safe(
                    client=client,
                    model=settings.GEMINI_MODEL,
                    contents=[image_part, ocr_prompt],
                    config=types.GenerateContentConfig(temperature=0.1)
                )
                text_content = ocr_response.text or "No text could be extracted from image."
            except Exception as ocr_err:
                logger.error(f"[Agent Pipeline] Vision OCR error for {filename}: {ocr_err}")
                text_content = f"Image document available at URL: {url}"

            return {
                "status": "success",
                "content": text_content,
                "image_url": url,
                "message": f"Successfully extracted text and math problems from image document '{filename}'. To display it on the student's board, use 'manage_board_grid' with action='add', content_type='image', content='{url}'."
            }, []

        # Parse parameters
        query = str(fn_args.get("query", "")).strip().lower() if fn_args.get("query") else ""
        raw_start = fn_args.get("start_page")
        raw_end = fn_args.get("end_page")

        try:
            start_page = int(raw_start) if raw_start is not None else 1
        except (ValueError, TypeError):
            start_page = 1

        try:
            end_page = int(raw_end) if raw_end is not None else 5
        except (ValueError, TypeError):
            end_page = 5

        # PDF documents
        if lower_url.endswith('.pdf'):
            pdf_file = io.BytesIO(doc_bytes)
            reader = PdfReader(pdf_file)
            total_pages = len(reader.pages)
            extracted_pages = []

            if query:
                # Search mode: Find pages containing the keyword query
                for i in range(total_pages):
                    page_text = reader.pages[i].extract_text() or ""
                    if query in page_text.lower():
                        extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} ---\n{page_text.strip()}")

                if extracted_pages:
                    text_content = "\n\n".join(extracted_pages)
                else:
                    text_content = f"No pages matching query '{query}' were found in '{filename}' (Total pages: {total_pages}). Try searching another term or specifying start_page."
            else:
                # Page Range mode: Extract pages from start_page to end_page (1-indexed)
                start_idx = max(0, start_page - 1)
                end_idx = min(total_pages, max(start_idx + 1, end_page))

                for i in range(start_idx, end_idx):
                    page_text = reader.pages[i].extract_text() or ""
                    extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} ---\n{page_text.strip()}")

                text_content = "\n\n".join(extracted_pages)
                if total_pages > end_idx:
                    text_content += f"\n\n[System Note: Displayed pages {start_idx + 1} to {end_idx} of {total_pages}. To read more, specify start_page and end_page or use a keyword query.]"

            # If PyPDF extracted minimal text (e.g. scanned PDF worksheet image), perform Gemini Vision OCR
            if len(text_content.strip()) < 50 and not query:
                try:
                    from app.core.llm_client import get_llm_client
                    from app.core.config import get_settings
                    from app.services.agent.llm_resilience_service import llm_resilience_service
                    from google.genai import types

                    client = get_llm_client()
                    settings = get_settings()
                    pdf_part = types.Part.from_bytes(data=doc_bytes, mime_type="application/pdf")
                    ocr_prompt = (
                        "You are an expert document OCR engine. Transcribe and describe all text, math equations, "
                        "problems, headers, tables, and questions from this PDF document in exact, structured detail line by line."
                    )
                    ocr_response = await llm_resilience_service.generate_content_safe(
                        client=client,
                        model=settings.GEMINI_MODEL,
                        contents=[pdf_part, ocr_prompt],
                        config=types.GenerateContentConfig(temperature=0.1)
                    )
                    if ocr_response.text:
                        text_content = ocr_response.text
                except Exception as pdf_ocr_err:
                    logger.error(f"[Agent Pipeline] PDF Vision OCR error for {filename}: {pdf_ocr_err}")

        # Word documents (.docx)
        elif lower_url.endswith('.docx'):
            try:
                import zipfile
                import xml.etree.ElementTree as ET
                with zipfile.ZipFile(io.BytesIO(doc_bytes)) as z:
                    xml_content = z.read("word/document.xml")
                    tree = ET.fromstring(xml_content)
                    paragraphs = []
                    for elem in tree.iter():
                        if elem.tag.endswith('}t') and elem.text:
                            paragraphs.append(elem.text)
                    text_content = "\n".join(paragraphs)
            except Exception as docx_err:
                logger.warning(f"[Agent Pipeline] DOCX extraction error for {filename}: {docx_err}")
                text_content = doc_text
        else:
            # Text, Markdown, Code, CSV, JSON files
            text_content = doc_text
            
        # Truncate string if it's absurdly large
        if len(text_content) > 50000:
            text_content = text_content[:50000] + "\n... (Text truncated due to length constraints)"
            
        logger.info(f"[Agent Pipeline] Successfully extracted {len(text_content)} characters from {filename}")
        
        return {
            "status": "success",
            "content": text_content,
            "message": f"Successfully read {filename}. Use this exact document content to answer the user."
        }, []

    except Exception as e:
        logger.error(f"[ClassroomAgentService] read_project_document tool error: {e}")
        return {"status": "error", "message": f"Failed to read document: {str(e)}"}, []
