import asyncio
import io
import logging
import uuid
import re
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
    """Safely extracts text string from a PyMuPDF page object in columnar reading order."""
    raw = page.get_text("text", sort=True)
    if isinstance(raw, str):
        return raw
    return str(raw or "")

def _analyze_pdf_structure(doc: Any) -> dict:
    """
    Fast-scans all pages of a PDF in memory (<15ms) to construct an intelligent Study Map:
    - Extracts native Table of Contents (TOC).
    - Detects blank / empty white pages (0 text, 0 images, <= 2 vector drawings).
    - Detects title / cover / front-matter pages (sparse text, < 50 chars, no images).
    - Identifies highest-value study pages (practice problem sets, core chapter definitions).
    """
    total = len(doc)
    toc = doc.get_toc() or []  # [[level, title, page_number], ...]
    blank_pages: List[int] = []
    cover_pages: List[tuple[int, str]] = []
    exercise_pages: List[tuple[int, str]] = []
    high_value_pages: List[tuple[int, str]] = []

    for i in range(total):
        page_num = i + 1
        page = doc[i]
        text = _get_page_text(page).strip()
        imgs = len(page.get_images())
        dwgs = len(page.get_drawings())
        text_len = len(text)

        # 1. Blank white page (0 text, no images, <= 2 drawings)
        if text_len == 0 and imgs == 0 and dwgs <= 2:
            blank_pages.append(page_num)
            continue

        # 2. Cover / Front-matter / Sparse title page (< 50 chars, no images, <= 2 drawings)
        if text_len < 50 and imgs == 0 and dwgs <= 2:
            first_line = text.split("\n")[0].strip() if text else "Cover"
            cover_pages.append((page_num, first_line[:40]))
            continue

        # 3. Content page analysis
        lower_t = text.lower()
        first_line = ""
        for line in text.split("\n"):
            clean = line.strip()
            if len(clean) > 4:
                first_line = clean[:60]
                break

        is_ex = any(k in lower_t for k in ["exercise", "problem set", "practice problems", "questions", "homework", "quiz", "review questions"])
        if is_ex:
            exercise_pages.append((page_num, first_line or "Exercise / Problem Set"))
        elif text_len >= 200 or any(k in lower_t for k in ["chapter", "section", "definition", "theorem", "introduction", "unit", "summary"]):
            high_value_pages.append((page_num, first_line or "Chapter Content"))

    return {
        "total_pages": total,
        "toc": toc,
        "blank_pages": blank_pages,
        "cover_pages": cover_pages,
        "exercise_pages": exercise_pages[:8],
        "high_value_pages": high_value_pages[:10],
    }

def _format_study_map(doc_struct: dict, filename: str) -> str:
    """Formats a concise study guide and page directory from document structure."""
    total = doc_struct["total_pages"]
    blanks = doc_struct["blank_pages"]
    covers = doc_struct["cover_pages"]
    ex_pages = doc_struct["exercise_pages"]
    high_pages = doc_struct["high_value_pages"]
    toc = doc_struct["toc"]

    lines = [f"[DOCUMENT STUDY MAP & SMART PAGE DIRECTORY FOR '{filename}']"]
    lines.append(f"• Total Pages: {total}")

    if blanks:
        blank_str = ", ".join([str(p) for p in blanks[:15]]) + ("..." if len(blanks) > 15 else "")
        lines.append(f"• Blank / Empty White Pages: Pages {blank_str} (CRITICAL: DO NOT recommend or study these pages).")
    if covers:
        cover_str = ", ".join([f"Page {p} ('{t}')" for p, t in covers[:5]])
        lines.append(f"• Cover / Front-matter Pages: {cover_str} (CRITICAL: Non-content pages, do not recommend).")

    if ex_pages:
        lines.append("• Recommended Practice & Exercise Pages:")
        for p, desc in ex_pages:
            lines.append(f"  - Page {p}: {desc}")

    if high_pages:
        lines.append("• Recommended Key Concept & Chapter Pages:")
        for p, desc in high_pages[:6]:
            lines.append(f"  - Page {p}: {desc}")

    if toc:
        lines.append("• Document Table of Contents:")
        for item in toc[:12]:
            lvl, title, p = item[0], item[1], item[2]
            indent = "  " * min(lvl, 3)
            lines.append(f"{indent}- {title} (Page {p})")

    lines.append(
        "\n[AI TUTOR GUIDANCE]: Never recommend blank or cover pages (such as Page 1 if blank). "
        "Recommend the high-value chapter or exercise pages listed above, and ask the student which one they would like to begin with."
    )
    return "\n".join(lines)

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
    Intelligently identifies blank/cover pages and provides a structured study map.
    """
    try:
        import pymupdf
        doc = pymupdf.open(stream=doc_bytes, filetype="pdf")
        total_pages = len(doc)
        if total_pages == 0:
            return f"PDF document '{filename}' is empty."

        if start_page > total_pages:
            return (
                f"[ERROR: Page {start_page} does not exist in '{filename}'.\n"
                f"• This document only contains {total_pages} total pages (Pages 1 to {total_pages}).\n"
                f"• The final page of this document is Page {total_pages}.\n"
                f"CRITICAL AI TUTOR INSTRUCTION: Inform the student immediately that the document only has {total_pages} pages. "
                f"If you need to show the final page on the board, use Page {total_pages} (`/api/v1/documents/{{document_id}}/pages/{total_pages}`). "
                f"NEVER claim you are displaying Page {start_page} because it does not exist.]"
            )

        lower_query = (query or "").lower().strip()
        is_exploratory_query = any(k in lower_query for k in [
            "top page", "pages to study", "what to study", "best page", "recommend",
            "overview", "summary", "chapters", "outline", "toc", "table of content", "structure", "roadmap"
        ])

        # If user asks for top pages or overview, generate the study map directly!
        if is_exploratory_query:
            doc_struct = _analyze_pdf_structure(doc)
            return _format_study_map(doc_struct, filename)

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
            doc_struct = _analyze_pdf_structure(doc)
            blank_set = set(doc_struct["blank_pages"])
            cover_dict = dict(doc_struct["cover_pages"])

            start_idx = max(0, start_page - 1)
            requested_pages = max(1, end_page - start_idx) if end_page > start_idx else 3
            max_end = min(total_pages, start_idx + min(requested_pages, 30))
            end_idx = min(max_end, max(start_idx + 1, end_page))

            # Sample to detect if PDF is completely or predominantly scanned
            sample_len = sum(len(_get_page_text(doc[i]).strip()) for i in range(min(5, total_pages)))
            is_scanned = (sample_len < 60)

            ocr_count = 0
            MAX_OCR_PAGES = 30

            total_extracted_chars = 0
            for i in range(start_idx, end_idx):
                if total_extracted_chars >= 20000:
                    break

                page_num = i + 1
                page = doc[i]
                page_text = _get_page_text(page).strip()
                imgs = len(page.get_images())
                dwgs = len(page.get_drawings())
                has_visuals = (imgs > 0 or dwgs > 2)

                # If blank white page
                if page_num in blank_set:
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[BLANK / EMPTY WHITE PAGE - 0 text, no diagrams. Do NOT study or recommend this page to the student.]"
                    )
                    continue

                # If cover or front-matter page
                if page_num in cover_dict:
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[COVER / TITLE PAGE: '{cover_dict[page_num]}' - Front-matter only, not a primary study page. Do NOT recommend for studying.]"
                    )
                    continue

                # If page has sparse text (< 60 chars) or document is scanned, run OCR
                if (len(page_text) < 60 or is_scanned) and ocr_count < MAX_OCR_PAGES:
                    try:
                        pix = page.get_pixmap(dpi=150)
                        ocr_text = _run_local_ocr(pix.tobytes("png"))
                        if ocr_text and len(ocr_text.strip()) > len(page_text):
                            logger.info(f"[Document Tool] OCR extracted {len(ocr_text)} chars on page {page_num} of {filename}")
                            page_text = ocr_text.strip()
                            ocr_count += 1
                    except Exception as ocr_err:
                        logger.warning(f"[Document Tool] OCR fallback error on page {page_num}: {ocr_err}")

                if not page_text:
                    if has_visuals:
                        page_text = f"[VISUAL FIGURE / DIAGRAM ONLY - Contains {imgs} image(s)/diagram with minimal text. Display on board if needed.]"
                    else:
                        page_text = "[BLANK / EMPTY WHITE PAGE - 0 text, no diagrams. Do NOT recommend this page to the student.]"

                total_extracted_chars += len(page_text)
                extracted_pages.append(f"--- PAGE {page_num} of {total_pages} ---\n{page_text}")

            result_parts = []
            # Prepend study map on turn 1 or when starting from page 1
            if start_idx == 0:
                result_parts.append(_format_study_map(doc_struct, filename))
                result_parts.append("=" * 45)

            result_parts.append("\n\n".join(extracted_pages))
            if total_pages > end_idx:
                result_parts.append(f"\n\n[System Note: Displayed pages {start_idx + 1} to {end_idx} of {total_pages}.]")

            return "\n\n".join(result_parts)
    except Exception as pdf_err:
        logger.error(f"[Document Tool] PyMuPDF error for {filename}: {pdf_err}")
        return f"Error reading PDF '{filename}': {str(pdf_err)}"

async def _extract_single_doc(
    doc: ProjectDocument,
    query: str,
    start_page: int,
    end_page: int,
    force_vision: bool = False,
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
    # Query-based reads and force_vision scans are intentionally excluded from text caching
    is_pdf = lower_url.endswith('.pdf')
    can_cache_extracted = is_pdf and not query and not force_vision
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

    # Image documents: perform multimodal Vision service first (preserves 2D layout, columns, tables, math)
    if lower_url.endswith(('.png', '.jpg', '.jpeg', '.webp', '.svg', '.gif')):
        image_url = url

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

        # Primary: Gemini Vision (understands multi-column math worksheets, vertical arithmetic, diagrams)
        vision_desc = ""
        try:
            from app.shared.services.gemini_vision_service import gemini_vision_service
            vision_desc = await gemini_vision_service.describe_image(
                doc_bytes,
                filename=filename,
                mime_type=mime_type
            )
        except Exception as v_err:
            logger.warning(f"[Document Tool] Vision service failed for '{filename}': {v_err}")

        # Fallback: RapidOCR if vision service returned empty
        ocr_text = ""
        if not vision_desc or not vision_desc.strip():
            logger.info(f"[Document Tool] Vision description empty for '{filename}'. Running local OCR fallback...")
            ocr_text = await asyncio.to_thread(_run_local_ocr, doc_bytes)

        tutor_directive = (
            "\n\n[DOCUMENT USAGE DIRECTIVES]:\n"
            "1. Base your teaching directly on the verified text, questions, and formulas extracted from the student's document.\n"
            "2. Guide the student step-by-step through the problems without claiming images are blurry or unreadable when text is available.\n"
            "3. Never invent numbers, formulas, or questions that do not exist in the extracted text."
        )

        if vision_desc and vision_desc.strip():
            text_content = (
                f"[IMAGE: {filename} ({file_ext}, {file_size_kb}KB)]\n"
                f"Visual Image Description & OCR Transcription:\n{vision_desc.strip()}\n\n"
                f"Image URL: {url}\n"
                f"Note: You can display this image on the student's board with: `manage_board_grid(action='add', content_type='image', content='{url}', title='{filename}')`."
                f"{tutor_directive}"
            )
        elif ocr_text and ocr_text.strip():
            text_content = (
                f"[IMAGE: {filename} ({file_ext}, {file_size_kb}KB)]\n"
                f"Extracted text from image (local OCR fallback):\n{ocr_text.strip()}\n\n"
                f"Image URL: {url}\n"
                f"Note: You can display this image on the student's board with: `manage_board_grid(action='add', content_type='image', content='{url}', title='{filename}')`."
                f"{tutor_directive}"
            )
        else:
            partial = f"\nExtracted Text: {ocr_text.strip()}" if ocr_text and ocr_text.strip() else ""
            text_content = (
                f"[IMAGE: {filename} ({file_ext}, {file_size_kb}KB)]\n"
                f"Visual document (diagram, illustration, or photo).\n"
                f"Subject/Context hints: {name_hints}{partial}\n"
                f"Image URL: {url}\n"
                f"Note: You can display this image on the student's board with: `manage_board_grid(action='add', content_type='image', content='{url}', title='{filename}')`."
                f"{tutor_directive}"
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
        total_pdf_pages = 1
        try:
            import pymupdf
            _temp_pdf = pymupdf.open(stream=doc_bytes, filetype="pdf")
            total_pdf_pages = len(_temp_pdf)
        except Exception:
            pass

        page_num = max(1, min(total_pdf_pages, start_page))
        image_url = f"/api/v1/documents/{doc.id}/pages/{page_num}"

        # Multimodal Vision Analysis (DeepSeek Vision / Gemini Vision):
        # Triggered when force_vision is True, query challenges reading ("wrong", "misread", "scan"),
        # or when no digital text was detected on the page.
        is_visual_challenge = any(k in query.lower() for k in ["wrong", "scan", "look at", "columns", "misread", "vision", "diagram", "table"])
        needs_vision_scan = force_vision or is_visual_challenge or ("[Visual diagram / illustration or no text detected on this page]" in raw_extracted)

        if needs_vision_scan:
            try:
                import pymupdf
                doc_pdf = pymupdf.open(stream=doc_bytes, filetype="pdf")
                vision_blocks = []
                scan_start = max(0, start_page - 1)
                scan_end = min(len(doc_pdf), end_page)

                for p_idx in range(scan_start, scan_end):
                    pix = doc_pdf[p_idx].get_pixmap(dpi=150)
                    from app.shared.services.gemini_vision_service import gemini_vision_service
                    v_desc = await gemini_vision_service.describe_image(
                        pix.tobytes("png"),
                        filename=f"{filename} - Page {p_idx + 1}",
                        mime_type="image/png"
                    )
                    if v_desc:
                        vision_blocks.append(f"--- PAGE {p_idx + 1} (High-Precision 2D Layout & Column Vision Scan) ---\n{v_desc.strip()}")

                if vision_blocks:
                    vision_content = "\n\n".join(vision_blocks)
                    if force_vision or is_visual_challenge:
                        raw_extracted = (
                            f"[HIGH-PRECISION VISION SCAN (DeepSeek/Gemini)]:\n"
                            f"The following is a 2D spatial layout and column-by-column visual transcription of the page image:\n\n"
                            f"{vision_content}\n\n"
                            f"[RAW EXTRACTED TEXT]:\n{raw_extracted}"
                        )
                    else:
                        raw_extracted = raw_extracted.replace(
                            "[Visual diagram / illustration or no text detected on this page]",
                            f"Visual Diagram / Content Analysis:\n{vision_content}"
                        )
            except Exception as pdf_v_err:
                logger.warning(f"[Document Tool] Vision PDF page fallback error: {pdf_v_err}")

        honesty_directive_pdf = (
            "\n\n[CRITICAL DOCUMENT & STUDY GUIDELINES]:\n"
            "1. NEVER recommend a blank white page, copyright page, or cover sheet (e.g., Page 1 if it has no exercises or lessons) when recommending what to study.\n"
            "2. Direct the student to substantive chapter, problem set, or concept pages identified in the document structure.\n"
            "3. Do not claim handwriting or text is blurry if it is simply not in the extracted slice. Ask the student what section or problem they want to focus on.\n"
            "4. Never invent or hallucinate missing exercises or answers."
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

        from app.shared.services.document_progress_service import document_progress_service
        from app.shared.services.document_orchestrator_service import document_orchestrator

        active_doc, active_page = await document_progress_service.get_active_document_and_page(db, s_uuid)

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
                # Use Smart Document Orchestrator to match intent
                matched = document_orchestrator.match_document_to_intent(
                    all_docs,
                    user_message=query or raw_filename,
                    active_doc=active_doc
                )
                if matched:
                    target_docs = [matched]
                elif active_doc:
                    target_docs = [active_doc]
                else:
                    # Select the single best matching or first, never concatenate multiple unrelated documents
                    target_docs = [all_docs[0]]

        raw_start = fn_args.get("start_page")
        raw_end = fn_args.get("end_page")
        try:
            if raw_start is not None:
                start_page = int(raw_start)
            elif active_page and active_page > 1:
                start_page = active_page
            else:
                start_page = 1
        except (ValueError, TypeError):
            start_page = active_page or 1
        try:
            # Default to reading only 3 pages at a time to keep token usage lean.
            # When the user asks to "go to page X", AI should set start_page=X, end_page=X+2.
            end_page = int(raw_end) if raw_end is not None else (start_page + 2)
        except (ValueError, TypeError):
            end_page = start_page + 2

        force_vision = bool(fn_args.get("force_vision", False))
        combined_sections = []
        last_image_url = None

        for doc in target_docs:
            try:
                extracted, img_url = await _extract_single_doc(doc, query, start_page, end_page, force_vision=force_vision)
                recorded_page = start_page
                if img_url:
                    last_image_url = img_url
                    m_p = re.search(r'/pages/(\d+)', img_url)
                    if m_p:
                        recorded_page = int(m_p.group(1))
                combined_sections.append(
                    f"### DOCUMENT: {doc.filename}\n{extracted}"
                )
                await document_progress_service.record_active_document_page(db, s_uuid, doc.id, recorded_page)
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
                "CRITICAL INSTRUCTIONS FOR AI TUTOR:\n"
                "1. STUDY RECOMMENDATIONS: If the student asks for top pages or what to study, analyze the document structure. NEVER recommend blank white pages, empty margins, or cover pages (e.g. Page 1 if blank). Recommend the key chapters, formulas, or practice problems.\n"
                "2. STUDENT AGENCY: Ask the student what they want to do (e.g., 'Would you like to start with exercises on page X or review concepts on page Y?') rather than forcing an unprompted quiz question.\n"
                "3. TEACHING: Do NOT dump raw OCR text. Guide the student step-by-step and display relevant problems or diagrams on the board."
            )
        }
        if last_image_url:
            res_payload["image_url"] = last_image_url

        return res_payload, []

    except Exception as e:
        logger.error(f"[ClassroomAgentService] read_project_document tool error: {e}")
        return {"status": "error", "message": f"Failed to read document: {str(e)}"}, []
