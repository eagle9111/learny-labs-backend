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
    Uses the ASGI client address, resolved by the server's trusted proxy policy.
    """
    # ASGI server proxy handling must trust only explicitly configured proxy peers.
    # Reading forwarding headers here would let clients choose their own bucket.
    if request.client and request.client.host and _is_valid_ip(request.client.host):
        return request.client.host

    return "127.0.0.1"

def get_user_or_ip(request: Request) -> str:
    """
    Uses verified user identity set by authentication; public routes use client IP.
    """
    user_id = getattr(request.state, "authenticated_user_id", None)
    if user_id is not None:
        return f"user:{user_id}"

    return get_real_ip(request)

storage_uri = os.getenv("REDIS_URL") or os.getenv("RATELIMIT_STORAGE_URI") or "memory://"
limiter = Limiter(key_func=get_user_or_ip, storage_uri=storage_uri)

