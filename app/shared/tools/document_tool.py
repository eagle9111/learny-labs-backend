import asyncio
import io
import logging
import uuid
import re
import unicodedata
from typing import Any, List, Optional
import httpx
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.project import Project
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

def _detect_dominant_script(text: str) -> str:
    """Dynamically detects the dominant Unicode script (LATIN, ARABIC, CYRILLIC, CJK, etc.) without any hardcoded language rules."""
    counts: dict[str, int] = {}
    for ch in text:
        if ch.isalpha():
            name = unicodedata.name(ch, "")
            script = name.split()[0] if name else "OTHER"
            counts[script] = counts.get(script, 0) + 1
    if not counts:
        return "UNKNOWN"
    return max(counts, key=lambda k: counts[k])

def _analyze_pdf_structure(doc: Any, subject_context: str = "") -> dict:
    """
    Fast-scans all pages of a PDF in memory (<15ms) to construct an intelligent Study Map:
    - Extracts native Table of Contents (TOC).
    - Detects blank / empty white pages (0 text, 0 images, <= 2 vector drawings, or blank notices).
    - Preserves and prioritizes visual pages (diagrams, graphs, geometry, scanned worksheets).
    - Detects title / cover / front-matter pages (sparse text, < 60 chars, no images).
    - Detects copyright / publisher / ISBN / legal disclaimer boilerplate pages.
    - Dynamically filters out off-topic / script-mismatched content relative to the active session (language-agnostic).
    - Identifies first substantive study page (first_valuable_page) and all valuable pages to skip junk automatically.
    - Generates actionable skip reasoning so the AI tutor can inform the student with super intelligence.
    """
    total = len(doc)
    toc = doc.get_toc() or []  # [[level, title, page_number], ...]
    blank_pages: List[int] = []
    cover_pages: List[tuple[int, str]] = []
    copyright_pages: List[tuple[int, str]] = []
    front_matter_pages: List[tuple[int, str]] = []
    off_topic_pages: List[tuple[int, str]] = []
    valuable_pages: List[int] = []
    exercise_pages: List[tuple[int, str]] = []
    high_value_pages: List[tuple[int, str]] = []
    pages_meta: dict[int, dict[str, Any]] = {}

    ctx_words = set(re.findall(r'\w{3,}', (subject_context or "").lower()))
    ctx_script = _detect_dominant_script(subject_context) if subject_context else "UNKNOWN"

    legal_signals = [
        "all rights reserved",
        "tous droits réservés",
        "alle rechte vorbehalten",
        "todos los derechos reservados",
        "cataloging-in-publication",
        "without the prior written permission",
        "library of congress",
        "reproduced, stored in a retrieval system",
        "isbn",
        "issn",
        "doi:",
        "printed in the united states",
        "printed in",
        "first published",
        "published by",
        "copyright ©",
        "copyright \u00a9",
        "© 20",
        "© 19",
        "disclaimer:",
        "permissions department",
    ]

    for i in range(total):
        page_num = i + 1
        page = doc[i]
        text = _get_page_text(page).strip()
        imgs = len(page.get_images())
        drawings = page.get_drawings()
        dwg_items = sum(len(d.get("items", [])) for d in drawings)
        text_len = len(text)
        lower_t = text.lower()
        has_visuals = (imgs > 0 or dwg_items >= 2)

        # Clean alphanumeric characters to detect pages that are essentially blank with only punctuation/page numbers
        alpha_text = re.sub(r'[\s\d\-_/\\|.,:;~`!@#$%^&*()=+\[\]{}"\']', '', lower_t)

        # 1. Blank white page (0 meaningful text, NO images, <= 2 drawings, or explicit blank notice)
        # CRITICAL: If a page has images or drawings, it is NEVER blank!
        is_blank = (
            (len(alpha_text) < 4 and not has_visuals)
            or (("intentionally left blank" in lower_t or "blank page" in lower_t) and not has_visuals)
        )
        if is_blank:
            blank_pages.append(page_num)
            pages_meta[page_num] = {
                "status": "blank",
                "reason": "Blank / empty white page (no text, no diagrams)",
                "has_visuals": False,
                "summary": "Blank page"
            }
            continue

        # 2. Copyright / Publisher / Legal front-matter (typically pages 1-10, no visuals)
        if page_num <= 10 and not has_visuals:
            matched_legal = sum(1 for s in legal_signals if s in lower_t)
            is_ex = any(k in lower_t for k in ["exercise", "problem set", "solve the following", "homework", "quiz", "übung", "exercice", "ejercicio", "تمارين", "تدريب"])
            if matched_legal >= 2 or (matched_legal >= 1 and text_len < 600 and not is_ex):
                first_line = text.split("\n")[0].strip() if text else "Copyright & Legal Notice"
                reason = f"Copyright & Legal Notice: '{first_line[:40]}'"
                copyright_pages.append((page_num, first_line[:40]))
                pages_meta[page_num] = {
                    "status": "copyright",
                    "reason": reason,
                    "has_visuals": False,
                    "summary": first_line[:40]
                }
                continue

        # 3. Table of contents / Preface / Dedication in early pages (no visuals)
        if page_num <= 10 and not has_visuals and text_len < 1000:
            front_signals = [
                "table of contents", "contents\n", "table of content", "dedication", "dedicated to", "in memory",
                "to my parents", "to my wife", "to my family", "acknowledgments",
                "acknowledgements", "foreword", "preface", "epigraph", "in memory of",
                "holy bible", "scripture",
                "table des matières", "inhaltsverzeichnis", "índice", "فهرس", "مقدمة"
            ]
            if any(k in lower_t for k in front_signals):
                first_line = text.split("\n")[0].strip() if text else "Table of Contents / Preface"
                reason = f"Front-matter / Preface / TOC: '{first_line[:40]}'"
                front_matter_pages.append((page_num, first_line[:40]))
                pages_meta[page_num] = {
                    "status": "front_matter",
                    "reason": reason,
                    "has_visuals": False,
                    "summary": first_line[:40]
                }
                continue

        # 4. Cover / Title / Sparse front-matter page (< 60 chars, NO images, <= 2 drawings)
        if page_num <= 5 and text_len < 60 and not has_visuals:
            first_line = text.split("\n")[0].strip() if text else "Cover"
            reason = f"Cover / Title page: '{first_line[:40]}'"
            cover_pages.append((page_num, first_line[:40]))
            pages_meta[page_num] = {
                "status": "cover",
                "reason": reason,
                "has_visuals": False,
                "summary": first_line[:40]
            }
            continue

        # 5. Dynamic Script & Content Relevance (Universal, language-agnostic)
        if subject_context and text_len >= 40 and not has_visuals:
            page_script = _detect_dominant_script(text)
            page_words = set(re.findall(r'\w{3,}', lower_t))
            has_shared_topic = bool(ctx_words.intersection(page_words))
            # Universal numeric / scientific notation check (e.g. formulas, numbers, equations in any language)
            has_numeric_notation = bool(re.search(r'\d+[\s=+\-*/^.]+\d+|\b\d+\b', text))

            # If the session context is in a known script and this page is in a completely different script
            # with zero topic overlap and no numeric/formula content, it is dynamically off-topic:
            if (
                ctx_script not in ("UNKNOWN", "OTHER")
                and page_script not in ("UNKNOWN", "OTHER")
                and ctx_script != page_script
                and not has_shared_topic
                and not has_numeric_notation
            ):
                reason = f"Unrelated passage ({page_script.title()} script, active session is {ctx_script.title()})"
                off_topic_pages.append((page_num, reason))
                pages_meta[page_num] = {
                    "status": "off_topic",
                    "reason": reason,
                    "has_visuals": False,
                    "summary": f"{page_script.title()} passage"
                }
                continue

        # 6. Page is VALUABLE!
        valuable_pages.append(page_num)
        first_line = ""
        for line in text.split("\n"):
            clean = line.strip()
            if len(clean) > 4:
                first_line = clean[:60]
                break

        is_ex = any(k in lower_t for k in ["exercise", "problem set", "practice problems", "questions", "homework", "quiz", "review questions", "problems", "solve the following"])
        if is_ex:
            reason = "Practice exercises & problem set"
            exercise_pages.append((page_num, first_line or "Exercise / Problem Set"))
        elif has_visuals and text_len < 60:
            reason = f"Visual diagram / illustration ({imgs} image(s), {dwg_items} diagram item(s))"
            high_value_pages.append((page_num, reason))
        else:
            reason = "Core chapter lesson & concepts"
            high_value_pages.append((page_num, first_line or "Chapter Content"))

        pages_meta[page_num] = {
            "status": "valuable",
            "reason": reason,
            "has_visuals": has_visuals,
            "summary": first_line or reason
        }

    first_valuable_page = valuable_pages[0] if valuable_pages else 1

    return {
        "total_pages": total,
        "toc": toc,
        "blank_pages": blank_pages,
        "cover_pages": cover_pages,
        "copyright_pages": copyright_pages,
        "front_matter_pages": front_matter_pages,
        "off_topic_pages": off_topic_pages,
        "valuable_pages": valuable_pages,
        "first_valuable_page": first_valuable_page,
        "exercise_pages": exercise_pages[:8],
        "high_value_pages": high_value_pages[:10],
        "pages_meta": pages_meta,
    }

def _format_study_map(doc_struct: dict, filename: str) -> str:
    """Formats a concise study guide and page directory from document structure."""
    total = doc_struct["total_pages"]
    blanks = doc_struct["blank_pages"]
    covers = doc_struct["cover_pages"]
    copyrights = doc_struct.get("copyright_pages", [])
    off_topics = doc_struct.get("off_topic_pages", [])
    first_val = doc_struct.get("first_valuable_page", 1)
    ex_pages = doc_struct["exercise_pages"]
    high_pages = doc_struct["high_value_pages"]
    toc = doc_struct["toc"]

    lines = [f"[DOCUMENT STUDY MAP & SMART PAGE DIRECTORY FOR '{filename}']"]
    lines.append(f"• Total Pages: {total}")
    lines.append(f"• First Substantive Study Page: Page {first_val} (Front-matter/copyright automatically skipped).")

    if blanks:
        blank_str = ", ".join([str(p) for p in blanks[:15]]) + ("..." if len(blanks) > 15 else "")
        lines.append(f"• Blank / Empty White Pages: Pages {blank_str} (CRITICAL: DO NOT recommend or display these pages).")
    if covers:
        cover_str = ", ".join([f"Page {p} ('{t}')" for p, t in covers[:5]])
        lines.append(f"• Cover / Title Pages: {cover_str} (CRITICAL: Non-content pages, do not display).")
    if copyrights:
        cr_str = ", ".join([f"Page {p} ('{t}')" for p, t in copyrights[:5]])
        lines.append(f"• Copyright / Legal Notices: {cr_str} (CRITICAL: Boilerplate pages, do not display).")
    if off_topics:
        ot_str = ", ".join([f"Page {p} ({t})" for p, t in off_topics[:5]])
        lines.append(f"• Off-Topic / Skipped Pages: {ot_str} (CRITICAL: Unrelated to active session subject).")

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
        f"\n[AI TUTOR GUIDANCE]: Never display blank, cover, copyright, or off-topic pages on the blackboard. "
        f"Begin on Page {first_val} or the high-value exercise/chapter pages listed above, and post only valuable pages onto the blackboard."
    )
    return "\n".join(lines)

def _extract_pdf_content(
    doc_bytes: bytes,
    filename: str,
    query: str = "",
    start_page: int = 1,
    end_page: int = 50,
    subject_context: str = "",
    raw_start: Any = None,
) -> str:
    """
    Extracts text from PDF documents using PyMuPDF.
    Fast digital text extraction first; smart per-page local OCR fallback for scanned PDFs, formulas, and slides.
    Intelligently identifies blank/cover/off-topic pages and navigates directly to valuable content.
    Provides clear reasoning audit when pages are skipped so the AI tutor can inform the student.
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

        doc_struct = _analyze_pdf_structure(doc, subject_context=subject_context)

        # If user asks for top pages or overview, generate the study map directly!
        if is_exploratory_query:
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
            valuable_pages = doc_struct.get("valuable_pages", [])
            pages_meta = doc_struct.get("pages_meta", {})
            first_val = doc_struct.get("first_valuable_page", 1)

            orig_requested_page = start_page
            # Auto-advance past junk or off-topic if requested start_page is not valuable
            target_page = start_page
            if valuable_pages:
                if (raw_start is None or int(raw_start) <= 1) and start_page <= 1:
                    target_page = first_val
                elif target_page not in valuable_pages:
                    next_vals = [p for p in valuable_pages if p >= target_page]
                    if next_vals:
                        target_page = next_vals[0]
                    else:
                        target_page = valuable_pages[-1]

            # Audit which pages were skipped and why
            skipped_audit: List[tuple[int, str]] = []
            if target_page > orig_requested_page:
                for p in range(orig_requested_page, target_page):
                    p_meta = pages_meta.get(p, {})
                    p_reason = p_meta.get("reason", "Non-substantive or off-topic page")
                    skipped_audit.append((p, p_reason))
            elif orig_requested_page <= 1 and target_page > 1:
                for p in range(1, target_page):
                    p_meta = pages_meta.get(p, {})
                    p_reason = p_meta.get("reason", "Cover / blank / boilerplate page")
                    skipped_audit.append((p, p_reason))

            start_page = target_page
            end_page = max(end_page, start_page + 2)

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
                drawings = page.get_drawings()
                dwg_items = sum(len(d.get("items", [])) for d in drawings)
                has_visuals = (imgs > 0 or dwg_items >= 2)
                p_meta = pages_meta.get(page_num, {})
                p_status = p_meta.get("status", "valuable")

                if p_status == "blank":
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[BLANK / EMPTY WHITE PAGE - 0 content, no diagrams. Do NOT study or display this page on the board.]"
                    )
                    continue

                if p_status == "cover":
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[COVER / TITLE PAGE: '{p_meta.get('reason', 'Cover')}' - Front-matter only. Do NOT display on the board.]"
                    )
                    continue

                if p_status == "copyright":
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[COPYRIGHT / LEGAL NOTICE: '{p_meta.get('reason', 'Legal notice')}' - Publisher details. Do NOT display on the board.]"
                    )
                    continue

                if p_status == "front_matter":
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[FRONT-MATTER / TOC: '{p_meta.get('reason', 'Front matter')}' - Table of contents/preface. Do NOT display on the board.]"
                    )
                    continue

                if p_status == "off_topic":
                    extracted_pages.append(
                        f"--- PAGE {page_num} of {total_pages} ---\n"
                        f"[OFF-TOPIC / UNRELATED CONTENT: '{p_meta.get('reason', 'Off-topic')}' - Skipped to stay on subject. Do NOT display on the board.]"
                    )
                    continue

                # Valuable page handling:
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
                        page_text = f"[VISUAL FIGURE / DIAGRAM: Contains {imgs} image(s)/diagram with minimal text. Important educational visual — display on board if relevant.]"
                    else:
                        page_text = "[BLANK / EMPTY WHITE PAGE - 0 text, no diagrams. Do NOT recommend this page to the student.]"
                elif has_visuals and len(page_text) < 120:
                    page_text = f"[VISUAL FIGURE / WORKSHEET: Contains {imgs} image(s), {dwg_items} diagram item(s). Display on board via image_url if needed.]\n{page_text}"

                # Token efficiency: collapse excessive blank lines
                clean_text = re.sub(r'\n{3,}', '\n\n', page_text).strip()
                if len(clean_text) > 3000:
                    clean_text = clean_text[:3000] + "\n... (truncated for token efficiency)"

                total_extracted_chars += len(clean_text)
                extracted_pages.append(f"--- PAGE {page_num} of {total_pages} ---\n{clean_text}")

            result_parts = []

            # Lightweight, token-safe navigation note (only ~20 tokens instead of 1,200 tokens!)
            if skipped_audit:
                short_reasons = "; ".join([f"Page {p} ({r.split(':')[0]})" for p, r in skipped_audit[:3]])
                result_parts.append(
                    f"[Navigation: Jumped directly to Page {target_page}. "
                    f"Automatically skipped {len(skipped_audit)} non-valuable/off-topic page(s): {short_reasons}. "
                    f"Inform student in 1 brief sentence why you jumped directly to Page {target_page}.]"
                )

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
    raw_start: Any = None,
    subject_context: str = "",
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
        total_pdf_pages = 1
        first_valuable_page = 1
        valuable_pages: list[int] = []
        try:
            import pymupdf
            _temp_pdf = pymupdf.open(stream=doc_bytes, filetype="pdf")
            total_pdf_pages = len(_temp_pdf)
            doc_struct = _analyze_pdf_structure(_temp_pdf, subject_context=subject_context)
            first_valuable_page = doc_struct.get("first_valuable_page", 1)
            valuable_pages = doc_struct.get("valuable_pages", [])
        except Exception:
            pass

        target_page = start_page
        if valuable_pages:
            if (raw_start is None or int(raw_start) <= 1) and target_page <= 1:
                target_page = first_valuable_page
            elif target_page not in valuable_pages:
                next_vals = [p for p in valuable_pages if p >= target_page]
                if next_vals:
                    target_page = next_vals[0]
                else:
                    target_page = valuable_pages[-1]

        if target_page != start_page:
            logger.info(f"[Document Tool] Navigating from Page {start_page} to valuable Page {target_page} in {filename}")
            start_page = target_page
            end_page = max(end_page, start_page + 2)

        page_num = max(1, min(total_pdf_pages, start_page))
        image_url = f"/api/v1/documents/{doc.id}/pages/{page_num}"

        raw_extracted = await asyncio.to_thread(
            _extract_pdf_content,
            doc_bytes,
            filename,
            query,
            start_page,
            end_page,
            subject_context,
            raw_start,
        )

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
            "1. NEVER display or recommend a blank white page, copyright disclaimer, ISBN sheet, or cover page (e.g., Page 1 or 2 if boilerplate) onto the blackboard!\n"
            "2. Direct the student straight to substantive chapter, problem set, formula, or concept pages identified in the document structure.\n"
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

        # Determine subject context from project and session
        project_obj = None
        if session_obj.project_id:
            res_p = await db.execute(select(Project).filter(Project.id == session_obj.project_id))
            project_obj = res_p.scalars().first()

        subject_parts = []
        if project_obj and project_obj.subject:
            subject_parts.append(str(project_obj.subject))
        if project_obj and project_obj.name:
            subject_parts.append(str(project_obj.name))
        if session_obj.name:
            subject_parts.append(str(session_obj.name))
        if session_obj.learning_goal:
            subject_parts.append(str(session_obj.learning_goal))
        if query:
            subject_parts.append(query)
        subject_context = " ".join(subject_parts).strip()

        force_vision = bool(fn_args.get("force_vision", False))
        combined_sections = []
        last_image_url = None

        for doc in target_docs:
            try:
                extracted, img_url = await _extract_single_doc(
                    doc,
                    query,
                    start_page,
                    end_page,
                    force_vision=force_vision,
                    raw_start=raw_start,
                    subject_context=subject_context,
                )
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
                "1. SUPER-INTELLIGENT SKIP EXPLANATION: If the scanner skipped blank pages, covers, copyright notices, or off-topic sections (e.g. Arabic text or prefaces during a Math session), YOU MUST EXPLAIN THE REASON TO THE STUDENT in 1 concise sentence (e.g. 'I scanned ahead, skipped Pages 5–6 which contained unrelated Arabic text, and brought us straight to Page 7 for our math exercises.').\n"
                "2. STUDY RECOMMENDATIONS & BOARD DISPLAY: NEVER display or recommend blank white pages, cover pages, copyright notices, or publisher front-matter onto the blackboard. Always go straight to substantive lessons, problem sets, formulas, or diagrams.\n"
                "3. PRESERVE VISUALS: Pages containing diagrams, geometry, equations, or worksheets are valuable educational content — display them on the blackboard via image_url if relevant.\n"
                "4. STUDENT AGENCY: Ask the student what they want to do rather than forcing an unprompted quiz question.\n"
                "5. TEACHING: Do NOT dump raw OCR text. Guide the student step-by-step and display relevant problems or diagrams on the board."
            )
        }
        if last_image_url:
            res_payload["image_url"] = last_image_url

        return res_payload, []

    except Exception as e:
        logger.error(f"[ClassroomAgentService] read_project_document tool error: {e}")
        return {"status": "error", "message": f"Failed to read document: {str(e)}"}, []
