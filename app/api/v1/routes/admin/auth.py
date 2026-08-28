from fastapi import APIRouter, Depends, Response, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.db.connection import get_db
from app.schemas.admin_auth_schema import AdminLoginRequest, AdminLoginResponse, AdminUserResponse
from app.shared.services.admin_auth_service import authenticate_admin_user
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.models.token_blocklist import TokenBlocklist
from app.api.v1.routes.auth import _cookie_params, _hash_token, set_auth_cookies
from app.core.rate_limiter import limiter

router = APIRouter()


def set_admin_auth_cookies(request: Request, response: Response, access_token: str, refresh_token: str):
    params = _cookie_params()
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
        "access_token": access_token
    }


@router.get("/me", response_model=AdminUserResponse)
async def get_admin_me(current_admin: User = Depends(get_current_admin_user)):
    return current_admin


@router.post("/logout")
@limiter.limit("10/minute")
async def admin_logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    token = request.cookies.get("admin_refresh_token") or request.cookies.get("refresh_token")
    if token:
        token_hash = _hash_token(token)
        result = await db.execute(select(TokenBlocklist).filter(TokenBlocklist.jti == token_hash))
        existing = result.scalars().first()
        if not existing:
            db.add(TokenBlocklist(jti=token_hash))
            await db.commit()

    params = _cookie_params()
    response.delete_cookie(key="admin_access_token", **params)
    response.delete_cookie(key="admin_refresh_token", **params)

    public_params = params.copy()
    public_params["httponly"] = False
    response.delete_cookie(key="admin_logged_in", **public_params)
    
    return {"message": "Successfully logged out from admin portal"}
