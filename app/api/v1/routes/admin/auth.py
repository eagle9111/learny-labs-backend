from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Response, Request, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.connection import get_db
from app.schemas.admin_auth_schema import AdminLoginRequest, AdminLoginResponse, AdminUserResponse
from app.shared.services.admin_auth_service import authenticate_admin_user
from app.security.dependencies import get_current_admin_user
from app.security.jwt_handler import create_access_token, create_refresh_token, verify_token
from app.models.user import User
from app.models.token_blocklist import TokenBlocklist
from app.common.enums import OrgUserRole
from app.api.v1.routes.auth import _cookie_params, _hash_token, set_auth_cookies
from app.core.rate_limiter import limiter

router = APIRouter()


def set_admin_auth_cookies(request: Request, response: Response, access_token: str, refresh_token: str):
    params = _cookie_params(request)
    response.set_cookie(
        key="admin_access_token",
        value=access_token,
        max_age=30 * 24 * 60 * 60,
        **params,
    )
    response.set_cookie(
        key="admin_refresh_token",
        value=refresh_token,
        max_age=30 * 24 * 60 * 60,
        **params,
    )
    
    # Also set admin_logged_in cookie for frontend admin guard
    public_params = params.copy()
    public_params["httponly"] = False
    response.set_cookie(
        key="admin_logged_in",
        value="true",
        max_age=30 * 24 * 60 * 60,
        **public_params,
    )


@router.post("/login", response_model=AdminLoginResponse)
@limiter.limit("5/minute")
async def admin_login(
    request: Request,
    login_data: AdminLoginRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    admin_user, access_token, refresh_token = await authenticate_admin_user(
        login_data.email, login_data.password, db, request
    )
    set_admin_auth_cookies(request, response, access_token, refresh_token)
    return {
        "message": "Admin login successful",
        "user": admin_user,
        "access_token": access_token,
        "refresh_token": None
    }


@router.post("/refresh", response_model=AdminLoginResponse)
@limiter.limit("10/minute")
async def admin_refresh_token(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    token = request.cookies.get("admin_refresh_token") or request.cookies.get("refresh_token") or request.cookies.get("learny_admin_refresh_token")
    if not token:
        token = request.headers.get("X-Refresh-Token") or request.headers.get("x-refresh-token")
    if not token:
        try:
            body = await request.json()
            if isinstance(body, dict):
                token = body.get("refresh_token")
        except Exception:
            pass

    if not token:
        raise HTTPException(status_code=401, detail="Admin refresh token missing")

    token_hash = _hash_token(token)
    result = await db.execute(select(TokenBlocklist).filter(TokenBlocklist.jti == token_hash))
    blocked = result.scalars().first()
    if blocked:
        now = datetime.now(timezone.utc)
        blocked_at = blocked.blocked_at
        if blocked_at and blocked_at.tzinfo is None:
            blocked_at = blocked_at.replace(tzinfo=timezone.utc)
        if blocked_at and (now - blocked_at).total_seconds() < 30:
            user_id = verify_token(token, is_refresh=True)
            if user_id:
                result_user = await db.execute(
                    select(User).options(selectinload(User.organization)).filter(User.id == user_id)
                )
                user = result_user.scalars().first()
                if user and user.is_active and user.role == OrgUserRole.SUPER_ADMIN:
                    new_access_token = create_access_token(subject=str(user.id))
                    new_refresh_token = create_refresh_token(subject=str(user.id))
                    set_admin_auth_cookies(request, response, new_access_token, new_refresh_token)
                    return {
                        "message": "Admin session refreshed successfully",
                        "user": user,
                        "access_token": new_access_token,
                        "refresh_token": None
                    }

        raise HTTPException(status_code=401, detail="Token has been revoked")

    from app.shared.services.auth_service import refresh_user_token

    user, new_access_token, new_refresh_token = await refresh_user_token(token, db)
    if user.role != OrgUserRole.SUPER_ADMIN:
        raise HTTPException(status_code=403, detail="Forbidden: Superadmin privileges required")

    # Invalidate old refresh token
    db.add(TokenBlocklist(jti=token_hash))
    await db.commit()

    from app.shared.services.token_cleanup_service import maybe_cleanup_blocklist
    await maybe_cleanup_blocklist(db)

    set_admin_auth_cookies(request, response, new_access_token, new_refresh_token)
    return {
        "message": "Admin session refreshed successfully",
        "user": user,
        "access_token": new_access_token,
        "refresh_token": None
    }


@router.get("/me", response_model=AdminUserResponse)
async def get_admin_me(current_admin: User = Depends(get_current_admin_user)):
    return current_admin


@router.post("/logout")
@limiter.limit("10/minute")
async def admin_logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    raw_tokens: list[str] = []
    
    auth_header = request.headers.get("Authorization") or request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        raw_tokens.append(auth_header.split(" ", 1)[1].strip())

    for cookie_name in ("admin_access_token", "admin_refresh_token", "refresh_token", "access_token"):
        c_val = request.cookies.get(cookie_name)
        if c_val:
            raw_tokens.append(c_val)

    unique_hashes: set[str] = set()
    for tok in raw_tokens:
        if tok and isinstance(tok, str):
            tok_clean = tok.strip()
            if tok_clean:
                unique_hashes.add(_hash_token(tok_clean))

    for t_hash in unique_hashes:
        result = await db.execute(select(TokenBlocklist).filter(TokenBlocklist.jti == t_hash))
        if not result.scalars().first():
            db.add(TokenBlocklist(jti=t_hash, blocked_at=datetime.now(timezone.utc)))

    try:
        await db.commit()
    except Exception:
        await db.rollback()

    # Thoroughly delete all admin and user session cookies across domain and host scopes
    params = _cookie_params(request)
    domain = params.get("domain")
    cookie_keys = [
        "admin_access_token",
        "admin_refresh_token",
        "admin_logged_in",
        "learny_admin_token",
        "learny_admin_refresh_token",
        "access_token",
        "refresh_token",
        "logged_in",
    ]

    domains_to_clear: list[str | None] = [None]
    if domain:
        clean_domain = domain.lstrip(".")
        domains_to_clear.append(clean_domain)
        domains_to_clear.append(f".{clean_domain}")

    secure = params.get("secure", False)
    for key in cookie_keys:
        for d in domains_to_clear:
            for is_http_only in (True, False):
                response.delete_cookie(
                    key=key,
                    path="/",
                    domain=d,
                    samesite="lax",
                    secure=secure,
                    httponly=is_http_only,
                )
    
    return {"message": "Successfully logged out from admin portal"}
