from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse
from app.core.config import get_settings

# Endpoints that are exempt from CSRF checks (public/read-only)
_CSRF_EXEMPT_PREFIXES = (
    "/health",
    "/api/v1/health",
    "/api/v1/auth/google",
    "/api/v1/auth/refresh",
    "/api/v1/pricing/calculate",
    "/api/v1/pricing/validate-checkout",
    "/api/v1/payments/whish/callback",
    "/api/v1/auth/unsubscribe",
    "/docs",
    "/openapi.json",
    "/redoc",
)

# Only state-changing methods need CSRF protection
_CSRF_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class CSRFHeaderMiddleware(BaseHTTPMiddleware):
    """
    Lightweight CSRF protection for SPA + HttpOnly cookie authentication.

    Requires a custom `X-Requested-With: XMLHttpRequest` header on all
    state-changing requests (POST, PUT, PATCH, DELETE).

    Browsers enforce the Same-Origin Policy on custom headers, meaning a
    cross-origin form submission or img/script tag cannot set this header.
    Only JavaScript from the same origin (or an explicitly allowed CORS origin)
    can add it, which is exactly the SPA frontend.
    """

    async def dispatch(self, request: Request, call_next):
        if request.method in _CSRF_METHODS:
            origin = request.headers.get("origin")
            if origin and origin not in get_settings().cors_origins_list:
                return JSONResponse(status_code=403, content={"detail": "Origin is not allowed"})
            # Skip exempt paths
            path = request.url.path
            if not any(path.startswith(prefix) for prefix in _CSRF_EXEMPT_PREFIXES):
                csrf_header = request.headers.get("X-Requested-With", "")
                if csrf_header != "XMLHttpRequest":
                    return JSONResponse(
                        status_code=403,
                        content={"detail": "CSRF validation failed. Missing X-Requested-With header."}
                    )

        return await call_next(request)
