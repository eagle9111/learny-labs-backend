from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """
    Injects defensive HTTP security headers to protect against
    Clickjacking, MIME-sniffing, SSL stripping, and unsafe cross-origin references.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        response: Response = await call_next(request)
        
        # Enforce HTTPS across subdomains with HSTS preload readiness
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains; preload"
        
        # Prevent MIME type sniffing
        response.headers["X-Content-Type-Options"] = "nosniff"
        
        # Clickjacking mitigation: deny iframe embedding of API responses
        response.headers["X-Frame-Options"] = "DENY"
        
        # Restrict referrer leakage
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        
        # Restrict sensitive browser APIs
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        
        return response
