from fastapi import HTTPException, status

MAX_TOTAL_SIZE_MB = 50
MAX_TOTAL_SIZE_BYTES = MAX_TOTAL_SIZE_MB * 1024 * 1024
MAX_DOCUMENT_PAGES = 30

ALLOWED_TYPES = {
    "image": {
        "types": {"image/png", "image/jpeg", "image/jpg"},
        "max_size_mb": 3,
        "max_size_bytes": 3 * 1024 * 1024
    },
    "document": {
        "types": {"application/pdf", "application/json", "text/markdown", "text/csv", "application/csv", "text/plain", "application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
        "max_size_mb": 10,
        "max_size_bytes": 10 * 1024 * 1024
    },
}

def validate_upload_file(content_type: str | None, file_size: int, filename: str | None):
    """
    Validates an individual file based on its content type and size exactly.
    Raises HTTPException if validation fails.
    """
    if not content_type:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content type is missing."
        )

    display_name = filename or "unnamed_file"

    # Find the category for this content type
    matched_category = None
    for category, rules in ALLOWED_TYPES.items():
        if content_type in rules["types"]:
            matched_category = category
            break

    if not matched_category:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File {display_name} has an unsupported type: {content_type}. Allowed types are images (PNG/JPG) and documents (PDF/CSV/MD/TXT/DOCX)."
        )

    rules = ALLOWED_TYPES[matched_category]
    if file_size > rules["max_size_bytes"]:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"{matched_category.capitalize()} {display_name} exceeds the maximum allowed size of {rules['max_size_mb']}MB."
        )

MAX_CHARS_PER_PAGE = 3000
MAX_DOCUMENT_CHARS = MAX_DOCUMENT_PAGES * MAX_CHARS_PER_PAGE

def validate_document_length(file_bytes: bytes, content_type: str, filename: str | None = None):
    """
    Validates document length (PDF pages, or text/docx character equivalents).
    Raises HTTPException 400 if length exceeds MAX_DOCUMENT_PAGES (30 pages).
    """
    display_name = filename or "unnamed_file"
    
    # 1. Check PDF pages
    if content_type == "application/pdf" or display_name.lower().endswith(".pdf"):
        try:
            import io
            from pypdf import PdfReader
            pdf_file = io.BytesIO(file_bytes)
            reader = PdfReader(pdf_file)
            page_count = len(reader.pages)
            if page_count > MAX_DOCUMENT_PAGES:
                clean_name = f"{display_name[:25]}..." if len(display_name) > 28 else display_name
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"'{clean_name}' exceeds the limit of {MAX_DOCUMENT_PAGES} pages ({page_count} pages found)."
                )
        except HTTPException:
            raise
        except Exception:
            pass

    # 2. Check Text-based lengths (Approx 3000 chars = 1 page)
    elif content_type in ["text/markdown", "text/csv", "application/csv", "text/plain", "application/json"] or display_name.lower().endswith((".txt", ".md", ".csv", ".json")):
        try:
            text = file_bytes.decode('utf-8', errors='ignore')
            char_count = len(text)
            if char_count > MAX_DOCUMENT_CHARS:
                clean_name = f"{display_name[:25]}..." if len(display_name) > 28 else display_name
                est_pages = (char_count // MAX_CHARS_PER_PAGE) + 1
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"'{clean_name}' exceeds the limit. Estimated {est_pages} pages ({char_count} chars). Max allowed is {MAX_DOCUMENT_PAGES} pages."
                )
        except HTTPException:
            raise
        except Exception:
            pass

    # 3. Check DOCX lengths by stripping XML tags
    elif content_type == "application/vnd.openxmlformats-officedocument.wordprocessingml.document" or display_name.lower().endswith(".docx"):
        try:
            import io
            import zipfile
            import re
            docx_file = io.BytesIO(file_bytes)
            with zipfile.ZipFile(docx_file) as z:
                if 'word/document.xml' in z.namelist():
                    xml_content = z.read('word/document.xml')
                    # Strip XML tags to get raw text length
                    text_only = re.sub(b'<[^>]+>', b'', xml_content)
                    char_count = len(text_only)
                    if char_count > MAX_DOCUMENT_CHARS:
                        clean_name = f"{display_name[:25]}..." if len(display_name) > 28 else display_name
                        est_pages = (char_count // MAX_CHARS_PER_PAGE) + 1
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"'{clean_name}' exceeds the limit. Estimated {est_pages} pages ({char_count} chars). Max allowed is {MAX_DOCUMENT_PAGES} pages."
                        )
        except HTTPException:
            raise
        except Exception:
            pass

