import ipaddress
from urllib.parse import urlparse
from fastapi import HTTPException, status

def validate_safe_storage_url(url: str) -> str:
    """
    Validates outbound storage URLs to prevent Server-Side Request Forgery (SSRF).
    - Requires HTTPS protocol.
    - Rejects localhost, internal DNS domains, and RFC 1918/link-local/loopback IP addresses.
    """
    if not url or not isinstance(url, str):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid document URL format"
        )

    parsed = urlparse(url.strip())
    if parsed.scheme.lower() != "https":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document storage URL must use secure HTTPS scheme"
        )

    hostname = parsed.hostname
    if not hostname:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Document storage URL is missing hostname"
        )

    hostname = hostname.lower()

    # Block localhost and private/reserved/link-local IP addresses (e.g. cloud metadata 169.254.169.254)
    try:
        ip = ipaddress.ip_address(hostname)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Outbound requests to private or internal addresses are forbidden"
            )
    except ValueError:
        # Domain name checks
        if (
            hostname in ("localhost", "127.0.0.1", "metadata.google.internal")
            or hostname.endswith(".local")
            or hostname.endswith(".internal")
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Outbound requests to local or internal hostnames are forbidden"
            )

    return url.strip()
