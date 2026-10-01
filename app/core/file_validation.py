import re
import logging
from fastapi import HTTPException, status

logger = logging.getLogger(__name__)

MAX_TOTAL_SIZE_MB = 50
MAX_TOTAL_SIZE_BYTES = MAX_TOTAL_SIZE_MB * 1024 * 1024
MAX_DOCUMENT_PAGES = 30
MAX_PROJECT_DOCUMENTS = 10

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

# Extensions that are NEVER allowed anywhere in the filename (even as intermediate segments).
# Blocks polyglot attacks like "report.pdf.php", "homework.docx.exe", "sheet.csv.html"
DANGEROUS_EXTENSIONS = frozenset({
    # Server-side script engines
    ".php", ".php3", ".php4", ".php5", ".php7", ".phtml", ".phar",
    ".asp", ".aspx", ".ashx", ".asmx",
    ".jsp", ".jspx", ".jspa",
    ".cgi", ".pl", ".py", ".rb", ".sh", ".bash", ".zsh",
    # Executable / installer formats
    ".exe", ".bat", ".cmd", ".com", ".msi", ".scr", ".pif",
    ".dll", ".sys", ".drv", ".vbs", ".vbe", ".wsf", ".wsh",
    ".ps1", ".psm1",
    # Web content that can embed scripts
    ".html", ".htm", ".xhtml", ".svg", ".xml", ".xsl", ".xslt",
    ".swf", ".jar", ".war", ".ear",
    # Archive types that can contain executables
    ".iso", ".dmg", ".apk", ".app",
})

# Magic byte signatures for allowed file types — validates actual content, not just the extension.
MAGIC_BYTES = {
    "image/png": [(0, b"\x89PNG\r\n\x1a\n")],
    "image/jpeg": [(0, b"\xff\xd8\xff")],
    "image/jpg": [(0, b"\xff\xd8\xff")],
    "image/webp": [(0, b"RIFF")],
    "application/pdf": [(0, b"%PDF")],
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [(0, b"PK\x03\x04")],  # DOCX is a ZIP
    "application/msword": [(0, b"\xd0\xcf\x11\xe0")],  # Legacy .doc OLE format
}

# Safe extensions mapped to their allowed content types
SAFE_EXTENSIONS = {
    ".png": {"image/png"},
    ".jpg": {"image/jpeg", "image/jpg"},
    ".jpeg": {"image/jpeg", "image/jpg"},
    ".webp": {"image/webp"},
    ".pdf": {"application/pdf"},
    ".json": {"application/json"},
    ".md": {"text/markdown"},
    ".csv": {"text/csv", "application/csv"},
    ".txt": {"text/plain"},
    ".log": {"text/plain"},
    ".doc": {"application/msword"},
    ".docx": {"application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
}



def validate_upload_file(content_type: str | None, file_size: int, filename: str | None, file_bytes: bytes | None = None):
    """
    Validates an individual file based on its content type, size, filename safety, and magic bytes.
    Raises HTTPException if validation fails.
    """
    if not content_type:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File content type is missing."
        )

    display_name = filename or "unnamed_file"

    # ─── Filename Security: Sanitize and check for attacks ───
    _validate_filename_security(display_name)

    # ─── Content-Type Allowlist Check ───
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

    # ─── Extension ↔ Content-Type Cross-Validation ───
    _validate_extension_matches_content_type(display_name, content_type)

    # ─── File Size Check ───
    rules = ALLOWED_TYPES[matched_category]
    if file_size > rules["max_size_bytes"]:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"{matched_category.capitalize()} {display_name} exceeds the maximum allowed size of {rules['max_size_mb']}MB."
        )

    # ─── Magic Byte Validation (if bytes available) ───
    if file_bytes is not None:
        _validate_magic_bytes(file_bytes, content_type, display_name)


def _validate_filename_security(filename: str):
    """
    Rejects filenames with dangerous extensions, path traversal, or null bytes.
    Catches polyglot attacks like 'report.pdf.php' or 'image.jpg.exe'.
    """
    # Null byte injection (bypass extension checks on some OS)
    if "\x00" in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename contains invalid characters."
        )

    # Path traversal
    if ".." in filename or "/" in filename or "\\" in filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename contains invalid path characters."
        )

    # Extremely long filenames (filesystem limit evasion)
    if len(filename) > 255:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename is too long (max 255 characters)."
        )

    # Extract ALL extensions: "report.pdf.php" → [".pdf", ".php"]
    lower_name = filename.lower()
    parts = lower_name.split(".")
    if len(parts) > 1:
        all_extensions = [f".{part}" for part in parts[1:] if part]
    else:
        all_extensions = []

    # Block if ANY segment is a dangerous extension
    for ext in all_extensions:
        if ext in DANGEROUS_EXTENSIONS:
            logger.warning(f"[FileValidation] Blocked dangerous extension in filename: {filename} (found: {ext})")
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"File '{filename}' contains a disallowed extension ({ext}). Only images and documents are accepted."
            )

    # Final extension must be in safe list
    final_ext = f".{parts[-1]}" if len(parts) > 1 and parts[-1] else ""
    if final_ext and final_ext not in SAFE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{final_ext}' is not supported. Allowed: {', '.join(sorted(SAFE_EXTENSIONS.keys()))}"
        )


def _validate_extension_matches_content_type(filename: str, content_type: str):
    """
    Cross-checks that the file extension matches the declared content-type.
    Prevents content-type spoofing (e.g., sending a .php file with 'application/pdf' content-type).
    """
    lower_name = filename.lower()
    parts = lower_name.rsplit(".", 1)
    if len(parts) < 2:
        return  # No extension to validate

    ext = f".{parts[1]}"
    allowed_types = SAFE_EXTENSIONS.get(ext)
    if allowed_types and content_type not in allowed_types:
        logger.warning(f"[FileValidation] Extension/content-type mismatch: {filename} has ext={ext} but content_type={content_type}")
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"File extension '{ext}' does not match the detected file type ({content_type}). Please upload a valid file."
        )


def _validate_magic_bytes(file_bytes: bytes, content_type: str, display_name: str):
    """
    Validates the first few bytes of the file against known file signatures.
    Catches renamed executables disguised as documents (e.g., an .exe renamed to .pdf).
    """
    signatures = MAGIC_BYTES.get(content_type)
    if not signatures:
        return  # No known signature for this type (text files have no magic bytes)

    for offset, expected_bytes in signatures:
        actual = file_bytes[offset:offset + len(expected_bytes)]
        if actual == expected_bytes:
            return  # Match found — file is valid

    # None of the expected signatures matched
    logger.warning(f"[FileValidation] Magic byte mismatch for {display_name}: expected {content_type} signature, got {file_bytes[:16].hex()}")
    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail=f"File '{display_name}' does not appear to be a valid {content_type} file. The file content does not match its declared type."
    )


MAX_CHARS_PER_PAGE = 3000
MAX_DOCUMENT_CHARS = MAX_DOCUMENT_PAGES * MAX_CHARS_PER_PAGE

def validate_document_length(file_bytes: bytes, content_type: str, filename: str | None = None, max_pages: int = MAX_DOCUMENT_PAGES):
    """
    Validates document length (PDF pages, or text/docx character equivalents).
    Raises HTTPException 400 if length exceeds max_pages (default 30 pages).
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
            if page_count > max_pages:
                clean_name = f"{display_name[:25]}..." if len(display_name) > 28 else display_name
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"'{clean_name}' exceeds the limit of {max_pages} pages ({page_count} pages found)."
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
            max_chars = max_pages * MAX_CHARS_PER_PAGE
            if char_count > max_chars:
                clean_name = f"{display_name[:25]}..." if len(display_name) > 28 else display_name
                est_pages = (char_count // MAX_CHARS_PER_PAGE) + 1
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"'{clean_name}' exceeds the limit. Estimated {est_pages} pages ({char_count} chars). Max allowed is {max_pages} pages."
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
            docx_file = io.BytesIO(file_bytes)
            with zipfile.ZipFile(docx_file) as z:
                if 'word/document.xml' in z.namelist():
                    xml_content = z.read('word/document.xml')
                    # Strip XML tags to get raw text length
                    text_only = re.sub(b'<[^>]+>', b'', xml_content)
                    char_count = len(text_only)
                    max_chars = max_pages * MAX_CHARS_PER_PAGE
                    if char_count > max_chars:
                        clean_name = f"{display_name[:25]}..." if len(display_name) > 28 else display_name
                        est_pages = (char_count // MAX_CHARS_PER_PAGE) + 1
                        raise HTTPException(
                            status_code=status.HTTP_400_BAD_REQUEST,
                            detail=f"'{clean_name}' exceeds the limit. Estimated {est_pages} pages ({char_count} chars). Max allowed is {max_pages} pages."
                        )
        except HTTPException:
            raise
        except Exception:
            pass


SUPPORT_ATTACHMENT_MAX_MB = 5
SUPPORT_ATTACHMENT_MAX_BYTES = SUPPORT_ATTACHMENT_MAX_MB * 1024 * 1024

SUPPORT_ALLOWED_CONTENT_TYPES = frozenset({
    "image/png",
    "image/jpeg",
    "image/jpg",
    "image/webp",
    "application/pdf",
    "text/plain",
    "application/json",
    "text/markdown",
    "text/csv",
    "application/csv",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
})


def validate_support_attachment(
    filename: str | None,
    content_type: str | None,
    file_size: int,
    file_bytes: bytes | None = None,
) -> None:
    """
    Validates an attachment submitted with a help or report inquiry.
    Enforces a strict 5MB maximum size, safe extensions, mime type allowlist,
    path traversal prevention, and magic byte verification.
    """
    if not filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Attachment filename is missing.",
        )

    if file_size > SUPPORT_ATTACHMENT_MAX_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Attachment '{filename}' exceeds the maximum allowed size of {SUPPORT_ATTACHMENT_MAX_MB}MB.",
        )

    # 1. Filename Security (null bytes, path traversal, polyglots, dangerous extensions)
    _validate_filename_security(filename)

    # 2. Content-Type Allowlist
    normalized_ct = (content_type or "application/octet-stream").split(";")[0].strip().lower()
    if normalized_ct not in SUPPORT_ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported attachment type '{normalized_ct}'. Allowed types are images (PNG, JPG, WEBP) and documents (PDF, TXT, LOG, CSV, JSON, DOCX).",
        )

    # 3. Extension matches content type
    _validate_extension_matches_content_type(filename, normalized_ct)

    # 4. Magic Byte signature verification
    if file_bytes is not None:
        if len(file_bytes) > SUPPORT_ATTACHMENT_MAX_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail=f"Attachment '{filename}' exceeds the maximum allowed size of {SUPPORT_ATTACHMENT_MAX_MB}MB.",
            )
        _validate_magic_bytes(file_bytes, normalized_ct, filename)

