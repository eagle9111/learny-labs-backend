import re
import logging
from fastapi import Request, FastAPI
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.core.config import get_settings

# Set up a basic logger for the application
logger = logging.getLogger("learny_labs")

def _get_cors_headers(request: Request) -> dict[str, str]:
    """
    Computes Access-Control headers for error responses so that browser CORS
    checks do not mask HTTP 4xx/5xx responses as generic CORS policy failures.
    """
    origin = request.headers.get("origin")
    if not origin:
        return {}

    settings = get_settings()
    cors_origin_regex = (
        r"^https://([a-zA-Z0-9-]+\.)?(learny-labs\.com|vercel\.app|ngrok-free\.app|ngrok-free\.dev|ngrok\.app|ngrok\.io)$"
        if settings.ENVIRONMENT.lower() == "production"
        else r"^https?://([a-zA-Z0-9-]+\.)?(localhost|127\.0\.0\.1|learny-labs\.com|lvh\.me|vercel\.app|ngrok-free\.app|ngrok-free\.dev|ngrok\.app|ngrok\.io|192\.168\.\d+\.\d+|10\.\d+\.\d+\.\d+|172\.(1[6-9]|2\d|3[01])\.\d+\.\d+)(:\d+)?$"
    )

    if origin in settings.cors_origins_list or bool(re.match(cors_origin_regex, origin)):
        return {
            "Access-Control-Allow-Origin": origin,
            "Access-Control-Allow-Credentials": "true",
            "Access-Control-Allow-Methods": "*",
            "Access-Control-Allow-Headers": "*",
        }
    return {}

def setup_exception_handlers(app: FastAPI):
    # Log and format HTTP exceptions cleanly
    @app.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code >= 400:
            logger.warning(f"❌ HTTP {exc.status_code} [{request.method} {request.url.path}]: {exc.detail}")
        headers = dict(exc.headers) if exc.headers else {}
        headers.update(_get_cors_headers(request))
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.detail},
            headers=headers
        )

    # Global catch-all for server crashes / 500 errors
    @app.exception_handler(Exception)
    async def global_exception_handler(request: Request, exc: Exception):
        logger.error(f"💥 REQUEST FAILED 500 [{request.method} {request.url.path}] - {type(exc).__name__}: {exc}")
        headers = _get_cors_headers(request)
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal server error occurred. Please try again later."},
            headers=headers
        )

