import logging
import uuid
import httpx
import io
from typing import Any, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
from pypdf import PdfReader

logger = logging.getLogger(__name__)

async def _extract_single_doc(
    doc: ProjectDocument,
    query: str,
    start_page: int,
    end_page: int
) -> tuple[str, str | None]:
    """
    Extracts text/content from a single ProjectDocument.
    Returns (extracted_text, optional_image_url).
    """
    url = str(doc.file_path)
    lower_url = url.lower()
    filename = str(doc.filename)

    logger.info(f"[Agent Pipeline] [TOOL] Reading document: {filename} from {url}")
    async with httpx.AsyncClient(timeout=25.0) as http_client:
        resp = await http_client.get(url)
        resp.raise_for_status()
        doc_bytes = resp.content
        doc_text = resp.text

    text_content = ""
    image_url = None

    # Image documents: perform Gemini Vision OCR
    if lower_url.endswith(('.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif')):
        image_url = url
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
        from app.shared.services.llm_resilience_service import llm_resilience_service
        from google.genai import types

        client = get_llm_client()
        settings = get_settings()
        ocr_prompt = (
            "You are an expert document OCR engine. Transcribe and describe all text, math equations, "
            "problems, headers, tables, numbers, and questions from this document image in exact, structured detail line by line."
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

    # PDF documents
    elif lower_url.endswith('.pdf'):
        pdf_file = io.BytesIO(doc_bytes)
        reader = PdfReader(pdf_file)
        total_pages = len(reader.pages)
        extracted_pages = []

        if query:
            for i in range(total_pages):
                page_text = reader.pages[i].extract_text() or ""
                if query in page_text.lower():
                    extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} ---\n{page_text.strip()}")

            if extracted_pages:
                text_content = "\n\n".join(extracted_pages)
            else:
                text_content = f"No pages matching query '{query}' were found in '{filename}' (Total pages: {total_pages})."
        else:
            start_idx = max(0, start_page - 1)
            end_idx = min(total_pages, max(start_idx + 1, end_page))

            for i in range(start_idx, end_idx):
                page_text = reader.pages[i].extract_text() or ""
                extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} ---\n{page_text.strip()}")

            text_content = "\n\n".join(extracted_pages)
            if total_pages > end_idx:
                text_content += f"\n\n[System Note: Displayed pages {start_idx + 1} to {end_idx} of {total_pages}. Specify start_page and end_page for more.]"

        # If minimal text extracted (scanned PDF), use Gemini Vision OCR
        if len(text_content.strip()) < 50 and not query:
            try:
                from app.core.llm_client import get_llm_client
                from app.core.config import get_settings
                from app.shared.services.llm_resilience_service import llm_resilience_service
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
        # Plain text, CSV, JSON, Markdown
        text_content = doc_text

    if len(text_content) > 40000:
        text_content = text_content[:40000] + "\n... (Truncated due to length constraints)"

    return text_content, image_url


async def execute(fn_args: dict[str, Any], db: AsyncSession | None, session_id: str) -> tuple[dict[str, Any], list[str]]:
    raw_filename = str(fn_args.get("filename", "")).strip()
    query = str(fn_args.get("query", "")).strip().lower()
    
    if not db or not session_id:
        return {"status": "error", "message": "Missing database session or context"}, []

    try:
        s_uuid = uuid.UUID(session_id)
        result_sess = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
        session_obj = result_sess.scalars().first()
        if not session_obj:
            return {"status": "error", "message": "Session not found"}, []

        # Find all documents in project or user
        all_docs: List[ProjectDocument] = []
        if session_obj.project_id:
            result_docs = await db.execute(select(ProjectDocument).filter(
                ProjectDocument.project_id == session_obj.project_id
            ))
            all_docs = list(result_docs.scalars().all())

        if not all_docs:
            result_user_docs = await db.execute(select(ProjectDocument).filter(
                ProjectDocument.user_id == session_obj.user_id
            ).limit(10))
            all_docs = list(result_user_docs.scalars().all())

        if not all_docs:
            return {"status": "error", "message": "No attached worksheets or documents found in this project."}, []

        # Target documents selection
        target_docs: List[ProjectDocument] = []
        if raw_filename:
            # Match by case-insensitive partial substring
            for d in all_docs:
                d_name = str(d.filename).lower()
                req_name = raw_filename.lower()
                if req_name in d_name or d_name in req_name:
                    target_docs.append(d)

        # If no direct filename match or filename omitted:
        if not target_docs:
            if len(all_docs) == 1:
                target_docs = [all_docs[0]]
            else:
                # Read all available sheets (up to 3)
                target_docs = all_docs[:3]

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

        combined_sections = []
        last_image_url = None

        for doc in target_docs:
            try:
                extracted, img_url = await _extract_single_doc(doc, query, start_page, end_page)
                if img_url:
                    last_image_url = img_url
                combined_sections.append(
                    f"### DOCUMENT: {doc.filename}\n{extracted}"
                )
            except Exception as single_err:
                logger.error(f"[Agent Pipeline] Error reading {doc.filename}: {single_err}")
                combined_sections.append(
                    f"### DOCUMENT: {doc.filename}\n(Error reading file: {str(single_err)})"
                )

        full_content = "\n\n".join(combined_sections)
        doc_names = ", ".join([str(d.filename) for d in target_docs])

        res_payload: dict[str, Any] = {
            "status": "success",
            "content": full_content,
            "message": f"Successfully retrieved content from: {doc_names}. Use this exact problem text, numbers, and constraints to actively teach the student and place the main objective on the blackboard."
        }
        if last_image_url:
            res_payload["image_url"] = last_image_url

        return res_payload, []

    except Exception as e:
        logger.error(f"[ClassroomAgentService] read_project_document tool error: {e}")
        return {"status": "error", "message": f"Failed to read document: {str(e)}"}, []
