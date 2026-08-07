from fastapi import Request, FastAPI
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
import logging

# Set up a basic logger for the application
logger = logging.getLogger("learny_labs")

def setup_exception_handlers(app: FastAPI):
    # This ensures that even expected HTTP errors are formatted cleanly
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        headers = dict(exc.headers) if exc.headers else None
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=headers
        )

    # This is the global "catch-all" for any unexpected server crashes/bugs
    # It prevents the app from crashing and returning HTML tracebacks to the user
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(f"Unhandled Server Error at {request.url.path}: {exc}", exc_info=True)
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal server error occurred. Please try again later."},
        )
