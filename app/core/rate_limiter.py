import ipaddress
import os
from starlette.requests import Request
from slowapi import Limiter

def _is_valid_ip(ip_str: str) -> bool:
    try:
        ipaddress.ip_address(ip_str)
        return True
    except ValueError:
        return False

def get_real_ip(request: Request) -> str:
    """
    Extracts and validates client IP address from trusted headers (Cloudflare / reverse proxy)
    with fallback to direct connection host.
    """
    # Cloudflare Header
    cf_ip = request.headers.get("CF-Connecting-IP")
    if cf_ip:
        clean_cf = cf_ip.strip()
        if _is_valid_ip(clean_cf):
            return clean_cf

    # X-Forwarded-For Header (first IP in chain is client IP)
    xff = request.headers.get("X-Forwarded-For")
    if xff:
        client_ip = xff.split(",")[0].strip()
        if client_ip and _is_valid_ip(client_ip):
            return client_ip

    # Direct connection host
    if request.client and request.client.host and _is_valid_ip(request.client.host):
        return request.client.host

    return "127.0.0.1"

storage_uri = os.getenv("REDIS_URL") or os.getenv("RATELIMIT_STORAGE_URI") or "memory://"
limiter = Limiter(key_func=get_real_ip, storage_uri=storage_uri)

