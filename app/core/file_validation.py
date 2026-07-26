from fastapi import HTTPException, status

MAX_TOTAL_SIZE_MB = 100
MAX_TOTAL_SIZE_BYTES = MAX_TOTAL_SIZE_MB * 1024 * 1024

ALLOWED_TYPES = {
    "image": {
        "types": {"image/png", "image/jpeg", "image/jpg"},
        "max_size_mb": 3,
        "max_size_bytes": 3 * 1024 * 1024
    },
    "document": {
        "types": {"application/pdf", "application/json", "text/markdown","application/csv","text/plain", "application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"},
        "max_size_mb": 10,
        "max_size_bytes": 10 * 1024 * 1024
    },
    "audio": {
        "types": {"audio/mpeg", "audio/mp3", "audio/wav", "audio/ogg"},
        "max_size_mb": 10,
        "max_size_bytes": 10 * 1024 * 1024
    },
    "video": {
        "types": {"video/mp4", "video/webm"},
        "max_size_mb": 50,
        "max_size_bytes": 50 * 1024 * 1024
    }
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
            detail=f"File {display_name} has an unsupported type: {content_type}. Allowed types are images, documents (PDF/TXT/DOCX), audio, and video."
        )

    rules = ALLOWED_TYPES[matched_category]
    if file_size > rules["max_size_bytes"]:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"{matched_category.capitalize()} {display_name} exceeds the maximum allowed size of {rules['max_size_mb']}MB."
        )
