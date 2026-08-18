from starlette.requests import Request
from slowapi import Limiter

def get_real_ip(request: Request) -> str:
    """
    Extracts the client's real IP address from proxy headers (e.g. Cloudflare, Nginx, Ngrok).
    Falls back to request.client.host if headers are absent.
    """
    # Cloudflare Header
    cf_ip = request.headers.get("CF-Connecting-IP")
    if cf_ip:
        return cf_ip.strip()

    # X-Forwarded-For Header (first IP in chain is client IP)
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        client_ip = xff.split(",")[0].strip()
        if client_ip:
            return client_ip

    # Fallback to direct connection host
    if request.client and request.client.host:
        return request.client.host

    return "127.0.0.1"

limiter = Limiter(key_func=get_real_ip)
