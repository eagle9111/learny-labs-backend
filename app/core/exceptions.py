from fastapi import Request, FastAPI
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
import logging

# Set up a basic logger for the application
logger = logging.getLogger("learny_labs")

def setup_exception_handlers(app: FastAPI):
    # Log and format HTTP exceptions cleanly
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code >= 400:
            logger.warning(f"❌ HTTP {exc.status_code} [{request.method} {request.url.path}]: {exc.detail}")
        headers = dict(exc.headers) if exc.headers else None
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=headers
        )

    # Global catch-all for server crashes / 500 errors
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(f"💥 REQUEST FAILED 500 [{request.method} {request.url.path}] - {type(exc).__name__}: {exc}")
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal server error occurred. Please try again later."},
        )
