import asyncio
import io
import logging
import uuid
from typing import Any, List, Optional
import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
from app.shared.services.cache_service import cache_service

logger = logging.getLogger(__name__)

_ocr_engine: Optional[Any] = None

def _get_ocr_engine() -> Any:
    global _ocr_engine
    if _ocr_engine is None:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _ocr_engine = RapidOCR()
            logger.info("[OCR] RapidOCR engine initialized.")
        except Exception as err:
            logger.error(f"[OCR] Failed to initialize RapidOCR: {err}")
            _ocr_engine = None
    return _ocr_engine

def _run_local_ocr(image_bytes: bytes) -> str:
    """
    Runs local ONNX OCR on image bytes (Arabic, English, French, German, Spanish).
    100% free, runs on local CPU with no external API calls or limits.
    """
    if not image_bytes:
        return ""
    try:
        engine = _get_ocr_engine()
        if not engine:
            return ""
        result, _ = engine(image_bytes)
        if not result:
            return ""
        lines: List[str] = []
        for item in result:
            if len(item) > 1 and item[1]:
                lines.append(str(item[1]).strip())
        return "\n".join(lines).strip()
    except Exception as e:
        logger.error(f"[OCR] Local OCR extraction error: {e}")
        return ""

def _get_page_text(page: Any) -> str:
    """Safely extracts text string from a PyMuPDF page object."""
    raw = page.get_text()
    if isinstance(raw, str):
        return raw
    return str(raw or "")

def _extract_pdf_content(
    doc_bytes: bytes,
    filename: str,
    query: str = "",
    start_page: int = 1,
    end_page: int = 50
) -> str:
    """
    Extracts text from PDF documents using PyMuPDF.
    Fast digital text extraction first; smart per-page local OCR fallback for scanned PDFs, formulas, and slides.
    """
    try:
        import pymupdf
        doc = pymupdf.open(stream=doc_bytes, filetype="pdf")
        total_pages = len(doc)
        if total_pages == 0:
            return f"PDF document '{filename}' is empty."

        extracted_pages: List[str] = []

        if query:
            MAX_QUERY_MATCHES = 10
            # Fast in-memory digital text scan across all pages (< 10ms)
            for i in range(total_pages):
                if len(extracted_pages) >= MAX_QUERY_MATCHES:
                    break
                page = doc[i]
                page_text = _get_page_text(page)
                if query in page_text.lower():
                    extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} ---\n{page_text.strip()}")

            if extracted_pages:
                res = "\n\n".join(extracted_pages)
                if total_pages > MAX_QUERY_MATCHES and len(extracted_pages) == MAX_QUERY_MATCHES:
                    res += f"\n\n[System Note: Returned top {MAX_QUERY_MATCHES} matching pages out of {total_pages} total pages.]"
                return res

            # If digital search found nothing, check if the PDF is scanned (sample first 5 pages)
            sample_len = sum(len(_get_page_text(doc[i]).strip()) for i in range(min(5, total_pages)))
            if sample_len < 50:
                # Scanned PDF: OCR first 5 pages
                for i in range(min(5, total_pages)):
                    page = doc[i]
                    pix = page.get_pixmap(dpi=150)
                    ocr_text = _run_local_ocr(pix.tobytes("png"))
                    if ocr_text:
                        extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} (Scanned OCR) ---\n{ocr_text.strip()}")
                if extracted_pages:
                    return "\n\n".join(extracted_pages)

            return f"No pages matching query '{query}' were found in '{filename}' (Total pages: {total_pages})."
        else:
            start_idx = max(0, start_page - 1)
            # Allow extracting up to requested end_page, with safety cap of 30 pages or 20,000 characters
            requested_pages = max(1, end_page - start_idx) if end_page > start_idx else 3
            max_end = min(total_pages, start_idx + min(requested_pages, 30))
            end_idx = min(max_end, max(start_idx + 1, end_page))

            # Sample to detect if PDF is completely or predominantly scanned
            sample_len = sum(len(_get_page_text(doc[i]).strip()) for i in range(min(5, total_pages)))
            is_scanned = (sample_len < 60)

            ocr_count = 0
            MAX_OCR_PAGES = 30  # Support up to 30 pages of OCR for lecture decks / slides

            total_extracted_chars = 0
            for i in range(start_idx, end_idx):
                if total_extracted_chars >= 20000:  # 20k char cap to keep token usage lean
                    break

                page = doc[i]
                page_text = _get_page_text(page).strip()

                # If page has sparse text (< 60 chars) or document is scanned, run OCR
                if (len(page_text) < 60 or is_scanned) and ocr_count < MAX_OCR_PAGES:
                    try:
                        pix = page.get_pixmap(dpi=150)
                        ocr_text = _run_local_ocr(pix.tobytes("png"))
                        if ocr_text and len(ocr_text.strip()) > len(page_text):
                            logger.info(f"[Document Tool] OCR extracted {len(ocr_text)} chars on page {i+1} of {filename}")
                            page_text = ocr_text.strip()
                            ocr_count += 1
                    except Exception as ocr_err:
                        logger.warning(f"[Document Tool] OCR fallback error on page {i+1}: {ocr_err}")

                if not page_text:
                    page_text = "[Visual diagram / illustration or no text detected on this page]"

                total_extracted_chars += len(page_text)
                extracted_pages.append(f"--- PAGE {i + 1} of {total_pages} ---\n{page_text}")

            text_content = "\n\n".join(extracted_pages)
            if total_pages > end_idx:
                text_content += f"\n\n[System Note: Displayed pages {start_idx + 1} to {end_idx} of {total_pages}.]"
            return text_content
    except Exception as pdf_err:
        logger.error(f"[Document Tool] PyMuPDF error for {filename}: {pdf_err}")
        return f"Error reading PDF '{filename}': {str(pdf_err)}"

async def _extract_single_doc(
    doc: ProjectDocument,
    query: str,
    start_page: int,
    end_page: int
) -> tuple[str, str | None]:
    """
    Extracts text/content from a single ProjectDocument.
    Returns (extracted_text, optional_image_url).

    Two-layer cache:
      Layer 1 – raw document bytes (TTL 30 min): avoids repeated HTTP downloads.
      Layer 2 – extracted text per page range (TTL 24 h): avoids repeated PDF
                 parsing / OCR on every AI tool call for the same pages.
    """
    filename = doc.filename or "document"
    url = str(doc.file_path)
    lower_url = url.lower()
    from app.core.url_validator import validate_safe_storage_url
    safe_url = validate_safe_storage_url(url)

    # ── Layer 2: extracted-text cache (for PDFs with a definite page range) ──
    # Query-based reads are intentionally excluded from text caching because the
    # matching pages depend on document content and would require a per-query key.
    is_pdf = lower_url.endswith('.pdf')
    can_cache_extracted = is_pdf and not query
    if can_cache_extracted:
        cached_text = await cache_service.get_extracted_text(url, start_page, end_page)
        if cached_text is not None:
            page_num = max(1, start_page)
            image_url = f"/api/v1/documents/{doc.id}/pages/{page_num}"
            logger.info(f"[Document Tool] Extracted-text cache HIT for {filename} pages {start_page}-{end_page}")
            return cached_text, image_url

    # ── Layer 1: raw bytes cache ──
    doc_bytes: Optional[bytes] = await cache_service.get_document(url)
    if doc_bytes is None:
        logger.info(f"[Document Tool] Reading document: {filename} from {safe_url}")
        async with httpx.AsyncClient(timeout=10.0) as http_client:
            resp = await http_client.get(safe_url)
            resp.raise_for_status()
            doc_bytes = resp.content
        # Store raw bytes for 30 minutes
        await cache_service.set_document(url, doc_bytes, ttl_seconds=1800)
    else:
        logger.info(f"[Document Tool] Raw-bytes cache HIT for {filename}")

    # We still need the raw text for non-binary formats
    doc_text = doc_bytes.decode("utf-8", errors="replace") if not lower_url.endswith(
        ('.pdf', '.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif', '.docx')
    ) else ""

    text_content = ""
    image_url = None

    # Image documents: perform local ONNX OCR + Gemini Vision for diagrams/visuals
    if lower_url.endswith(('.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif')):
        image_url = url
        ocr_text = await asyncio.to_thread(_run_local_ocr, doc_bytes)

        # Build smart context from filename metadata
        name_no_ext = filename.rsplit('.', 1)[0] if '.' in filename else filename
        name_hints = name_no_ext.replace('_', ' ').replace('-', ' ').replace('.', ' ').strip()
        file_ext = filename.rsplit('.', 1)[-1].upper() if '.' in filename else "IMAGE"
        file_size_kb = round(len(doc_bytes) / 1024, 1)

        mime_map = {
            '.png': 'image/png',
            '.jpg': 'image/jpeg',
            '.jpeg': 'image/jpeg',
            '.webp': 'image/webp',
            '.gif': 'image/gif',
        }
        mime_type = "image/png"
        for ext, m in mime_map.items():
            if lower_url.endswith(ext):
                mime_type = m
                break

        # For image documents, call Gemini Vision if local OCR is sparse (< 250 chars) or to extract complex visual/handwritten text
        vision_desc = ""
        if not ocr_text or len(ocr_text.strip()) < 250:
            logger.info(f"[Document Tool] Image '{filename}' has sparse OCR text ({len(ocr_text.strip()) if ocr_text else 0} chars). Analyzing with Gemini Vision...")
            from app.shared.services.gemini_vision_service import gemini_vision_service
            vision_desc = await gemini_vision_service.describe_image(
                doc_bytes,
                filename=filename,
                mime_type=mime_type
            )

        honesty_directive = (
            "\n\n[CRITICAL AI TUTOR HONESTY & ACCURACY DIRECTIVES]:\n"
            "1. You are a live AI Tutor, NOT a commercial OCR scanner.\n"
            "2. Base your teaching strictly on the verified text, questions, and formulas explicitly transcribed above.\n"
            "3. If the transcribed text contains only a few lines, is incomplete, or if parts of the worksheet are blurry or cut off, NEVER say 'I have read the entire worksheet and it's completed'!\n"
            "4. Honestly tell the student: 'I can decipher the following parts from your image: [...], but the rest of the text or handwriting appears blurry or cut off.'\n"
            "5. Ask the student: 'Could you type out or clarify the rest of the question so we can work through it together?'\n"
            "6. NEVER hallucinate or invent questions, numbers, or problem steps that are not explicitly present above."
        )

        if vision_desc:
            text_content = (
                f"[IMAGE: {filename} ({file_ext}, {file_size_kb}KB)]\n"
                f"Visual Image Description & OCR Transcription:\n{vision_desc}\n\n"
                f"Image URL: {url}\n"
                f"Note: You can display this image on the student's board with: `manage_board_grid(action='add', content_type='image', content='{url}', title='{filename}')`."
                f"{honesty_directive}"
            )
        elif ocr_text and len(ocr_text.strip()) >= 50:
            text_content = (
                f"[IMAGE: {filename} ({file_ext}, {file_size_kb}KB)]\n"
                f"Extracted text from image:\n{ocr_text}\n\n"
                f"Image URL: {url}\n"
                f"Note: You can display this image on the student's board with: `manage_board_grid(action='add', content_type='image', content='{url}', title='{filename}')`."
                f"{honesty_directive}"
            )
        else:
            partial = f"\nExtracted Text: {ocr_text.strip()}" if ocr_text and ocr_text.strip() else ""
            text_content = (
                f"[IMAGE: {filename} ({file_ext}, {file_size_kb}KB)]\n"
                f"Visual document (diagram, illustration, or photo with unreadable text).\n"
                f"Subject/Context hints: {name_hints}{partial}\n"
                f"Image URL: {url}\n"
                f"Note: You can display this image on the student's board with: `manage_board_grid(action='add', content_type='image', content='{url}', title='{filename}')`."
                f"{honesty_directive}"
            )

    # PDF documents: parse & OCR in background thread
    elif is_pdf:
        raw_extracted = await asyncio.to_thread(
            _extract_pdf_content,
            doc_bytes,
            filename,
            query,
            start_page,
            end_page
        )
        page_num = max(1, start_page)
        image_url = f"/api/v1/documents/{doc.id}/pages/{page_num}"

        # If a page is purely visual / diagram with no detected text, analyze with Gemini Vision
        if "[Visual diagram / illustration or no text detected on this page]" in raw_extracted:
            try:
                import pymupdf
                doc_pdf = pymupdf.open(stream=doc_bytes, filetype="pdf")
                if 0 <= (page_num - 1) < len(doc_pdf):
                    pix = doc_pdf[page_num - 1].get_pixmap(dpi=150)
                    from app.shared.services.gemini_vision_service import gemini_vision_service
                    vision_desc = await gemini_vision_service.describe_image(
                        pix.tobytes("png"),
                        filename=f"{filename} - Page {page_num}",
                        mime_type="image/png"
                    )
                    if vision_desc:
                        raw_extracted = raw_extracted.replace(
                            "[Visual diagram / illustration or no text detected on this page]",
                            f"Visual Diagram / Content Analysis:\n{vision_desc}"
                        )
            except Exception as pdf_v_err:
                logger.warning(f"[Document Tool] Gemini vision PDF page fallback error: {pdf_v_err}")

        honesty_directive_pdf = (
            "\n\n[CRITICAL AI TUTOR HONESTY & ACCURACY DIRECTIVES]:\n"
            "1. You are an AI Tutor, not an infallible OCR machine.\n"
            "2. If the extracted page text contains only headers, sparse lines, or partial problem statements, DO NOT pretend you read the entire page and NEVER claim 'it is completed'.\n"
            "3. State honestly what you can read from the page, and ask the student to confirm or provide any missing numbers or lines that may be faint or unextracted.\n"
            "4. Never invent or hallucinate missing problems or answers."
        )

        text_content = (
            f"[PDF VISUAL PAGE IMAGE: {image_url}]\n"
            f"Note: Post this page directly on the student's board with `manage_board_grid(action='add', content_type='image', content='{image_url}', title='{filename} - Page {page_num}')` so the student can view the exact visual page layout, formulas, and diagrams.\n\n"
            + raw_extracted
            + honesty_directive_pdf
        )

        # ── Layer 2 store: cache the fully built text for this page range ──
        if can_cache_extracted:
            await cache_service.set_extracted_text(url, start_page, end_page, text_content)
            logger.info(f"[Document Tool] Extracted-text cached for {filename} pages {start_page}-{end_page}")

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
            logger.warning(f"[Document Tool] DOCX extraction error for {filename}: {docx_err}")
            text_content = doc_text
    else:
        # Plain text, CSV, JSON, Markdown
        text_content = doc_text

    if len(text_content) > 20000:
        text_content = text_content[:20000] + "\n... (Truncated. Use start_page/end_page to read specific pages.)"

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
            # Default to reading only 3 pages at a time to keep token usage lean.
            # When the user asks to "go to page X", AI should set start_page=X, end_page=X+2.
            end_page = int(raw_end) if raw_end is not None else (start_page + 2)
        except (ValueError, TypeError):
            end_page = start_page + 2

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
                logger.error(f"[Document Tool] Error reading {doc.filename}: {single_err}")
                combined_sections.append(
                    f"### DOCUMENT: {doc.filename}\n(Error reading file: {str(single_err)})"
                )

        full_content = "\n\n".join(combined_sections)
        doc_names = ", ".join([str(d.filename) for d in target_docs])

        res_payload: dict[str, Any] = {
            "status": "success",
            "content": full_content,
            "message": (
                f"Successfully retrieved content from: {doc_names}. "
                "CRITICAL INSTRUCTION: Understand the context, topics, and questions from these pages. "
                "Do NOT dump or read out raw OCR text to the student! "
                "Actively teach the student by identifying the key problem or concept, guide them step-by-step, "
                "and display the problem/diagram cleanly on the board."
            )
        }
        if last_image_url:
            res_payload["image_url"] = last_image_url

        return res_payload, []

    except Exception as e:
        logger.error(f"[ClassroomAgentService] read_project_document tool error: {e}")
        return {"status": "error", "message": f"Failed to read document: {str(e)}"}, []
