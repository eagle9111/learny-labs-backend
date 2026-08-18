"""
Request body size limit middleware.
Prevents oversized POST/PUT/PATCH bodies from being loaded into memory
before FastAPI/Pydantic validation kicks in.
"""
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse

# 1 MB default max body size for JSON endpoints.
# File uploads go through UploadFile which uses SpooledTemporaryFile and is validated separately.
MAX_BODY_BYTES = 1 * 1024 * 1024  # 1 MB


class RequestBodyLimitMiddleware(BaseHTTPMiddleware):
    """
    Rejects requests with Content-Length exceeding MAX_BODY_BYTES.
    Does NOT affect multipart/form-data uploads (those are validated via file_validation.py).
    """

    async def dispatch(self, request: Request, call_next):
        # Only check state-changing methods with non-multipart bodies
        if request.method in {"POST", "PUT", "PATCH"}:
            content_type = (request.headers.get("content-type") or "").lower()
            # Skip multipart uploads — those are validated by file_validation.py
            if "multipart/form-data" not in content_type:
                content_length = request.headers.get("content-length")
                if content_length:
                    try:
                        length = int(content_length)
                        if length > MAX_BODY_BYTES:
                            return JSONResponse(
                                status_code=413,
                                content={"detail": f"Request body too large. Maximum allowed: {MAX_BODY_BYTES // 1024}KB."}
                            )
                    except ValueError:
                        pass

        return await call_next(request)
