from datetime import datetime, timedelta, timezone
from typing import Any, Union
import hmac
import hashlib
import uuid
from jose import jwt, JWTError
from app.core.config import get_settings

settings = get_settings()

def create_access_token(
    subject: Union[str, Any], expires_delta: timedelta | None = None
) -> str:
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES
        )
    to_encode = {"exp": expire, "sub": str(subject), "type": "access", "jti": str(uuid.uuid4())}
    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt

def create_refresh_token(
    subject: Union[str, Any], expires_delta: timedelta | None = None
) -> str:
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(
            days=settings.REFRESH_TOKEN_EXPIRE_DAYS
        )
    to_encode = {"exp": expire, "sub": str(subject), "type": "refresh", "jti": str(uuid.uuid4())}
    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_REFRESH_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt

def verify_token(token: str, is_refresh: bool = False) -> str | None:
    try:
        secret = settings.JWT_REFRESH_SECRET_KEY if is_refresh else settings.JWT_SECRET_KEY
        payload = jwt.decode(token, secret, algorithms=[settings.JWT_ALGORITHM],
                             options={"require_exp": True, "require_sub": True})
        
        token_type = payload.get("type")
        expected_type = "refresh" if is_refresh else "access"
        if token_type != expected_type:
            return None
            
        subject = payload.get("sub")
        return subject if isinstance(subject, str) and subject.strip() else None
    except JWTError:
        return None

def create_relink_ticket(
    subject: Union[str, Any], expires_delta: timedelta | None = None
) -> str:
    if expires_delta:
        expire = datetime.now(timezone.utc) + expires_delta
    else:
        expire = datetime.now(timezone.utc) + timedelta(minutes=15)
    to_encode = {"exp": expire, "sub": str(subject), "type": "relink_ticket"}
    encoded_jwt = jwt.encode(
        to_encode, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )
    return encoded_jwt

def verify_relink_ticket(ticket: str) -> str | None:
    try:
        payload = jwt.decode(
            ticket, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM],
            options={"require_exp": True, "require_sub": True}
        )
        if payload.get("type") != "relink_ticket":
            return None
        return payload.get("sub")
    except JWTError:
        return None


def generate_unsubscribe_token(email: str) -> str:
    """
    Generates a secure, tamper-proof HMAC-SHA256 signature for unsubscribe links
    so attackers cannot forge or unsubscribe other users' email addresses.
    """
    if not email:
        return ""
    clean_email = email.strip().lower()
    return hmac.new(
        settings.JWT_SECRET_KEY.encode(),
        f"unsubscribe:{clean_email}".encode(),
        hashlib.sha256,
    ).hexdigest()[:32]


def verify_unsubscribe_token(email: str, token: str) -> bool:
    """
    Verifies that the unsubscribe token matches the email using constant-time comparison.
    """
    if not email or not token:
        return False
    expected = generate_unsubscribe_token(email)
    return hmac.compare_digest(expected, token.strip())
