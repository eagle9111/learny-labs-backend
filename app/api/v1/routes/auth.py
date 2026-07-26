import hashlib
from fastapi import APIRouter, Depends, Response, Request, HTTPException
from sqlalchemy.orm import Session
from app.db.connection import get_db
from app.schemas.auth_schema import GoogleLoginRequest, LoginResponse, UserResponse
from app.services.core.auth_service import authenticate_google_user, refresh_user_token
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.token_blocklist import TokenBlocklist
from app.core.config import get_settings
from app.core.rate_limiter import limiter

router = APIRouter()
settings = get_settings()


def _cookie_params() -> dict:
    """Returns consistent cookie parameters for set and delete operations."""
    return {
        "httponly": True,
        "secure": settings.ENVIRONMENT == "production",
        "samesite": "lax",
        "path": "/",
    }


def set_auth_cookies(response: Response, access_token: str, refresh_token: str):
    params = _cookie_params()
    response.set_cookie(
        key="access_token",
        value=access_token,
        max_age=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        **params,
    )
    response.set_cookie(
        key="refresh_token",
        value=refresh_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        **params,
    )
    
    # Set a non-HttpOnly cookie so the frontend knows it's logged in
    # (prevents unnecessary /auth/me and /auth/refresh calls on page load)
    public_params = params.copy()
    public_params["httponly"] = False
    response.set_cookie(
        key="logged_in",
        value="true",
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        **public_params,
    )


def _hash_token(token: str) -> str:
    """Hash a token for safe storage in the blocklist."""
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/google/login", response_model=LoginResponse)
@limiter.limit("5/minute")
def google_login(request: Request, request_data: GoogleLoginRequest, response: Response, db: Session = Depends(get_db)):
    user, access_token, refresh_token = authenticate_google_user(request_data.token, db)
    set_auth_cookies(response, access_token, refresh_token)
    return {"message": "Successfully logged in", "user": user}


@router.post("/refresh", response_model=LoginResponse)
@limiter.limit("10/minute")
def refresh_token(request: Request, response: Response, db: Session = Depends(get_db)):
    token = request.cookies.get("refresh_token")
    if not token:
        raise HTTPException(status_code=401, detail="Refresh token missing")

    # Check if this token has been blocklisted (logged out)
    token_hash = _hash_token(token)
    blocked = db.query(TokenBlocklist).filter(TokenBlocklist.jti == token_hash).first()
    if blocked:
        raise HTTPException(status_code=401, detail="Token has been revoked")

    user, new_access_token, new_refresh_token = refresh_user_token(token, db)

    # Blocklist the old refresh token so it can't be reused
    db.add(TokenBlocklist(jti=token_hash))
    db.commit()

    # Probabilistically clean up expired tokens from the blocklist
    from app.services.core.token_cleanup_service import maybe_cleanup_blocklist
    maybe_cleanup_blocklist(db)

    set_auth_cookies(response, new_access_token, new_refresh_token)
    return {"message": "Successfully refreshed token", "user": user}


@router.post("/logout")
@limiter.limit("10/minute")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    # Blocklist the current refresh token so it can never be reused
    token = request.cookies.get("refresh_token")
    if token:
        token_hash = _hash_token(token)
        existing = db.query(TokenBlocklist).filter(TokenBlocklist.jti == token_hash).first()
        if not existing:
            db.add(TokenBlocklist(jti=token_hash))
            db.commit()

    # Delete cookies with matching attributes
    params = _cookie_params()
    response.delete_cookie(key="access_token", **params)
    response.delete_cookie(key="refresh_token", **params)
    
    public_params = params.copy()
    public_params["httponly"] = False
    response.delete_cookie(key="logged_in", **public_params)
    return {"message": "Successfully logged out"}


@router.get("/me", response_model=UserResponse)
def get_me(current_user: User = Depends(get_current_user)):
    return current_user
