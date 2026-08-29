import hashlib
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, Response, Request, HTTPException, File, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.connection import get_db
from app.schemas.auth_schema import (
    GoogleLoginRequest,
    LoginResponse,
    OrgRegistrationResponse,
    UserResponse,
    OrgRegistrationRequest,
    JWTLoginRequest,
    SendVerificationCodeRequest,
    ForgotPasswordRequest,
    ChangePasswordRequest,
    UpdateOrganizationRequest,
    DeleteAccountRequest,
    ContactSupportRequest,
    RefreshTokenRequest
)
from app.shared.services.auth_service import (
    authenticate_google_user,
    refresh_user_token,
    authenticate_jwt_user,
    register_organization,
    reset_organization_password,
    change_user_password,
    update_organization_profile,
    delete_user_account
)
from app.shared.services.verification_service import send_verification_code
from app.security.jwt_handler import create_access_token, create_refresh_token, verify_token
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.token_blocklist import TokenBlocklist
from app.core.config import get_settings
from app.core.rate_limiter import limiter
from app.shared.services.cloudflare_service import upload_file_to_r2

router = APIRouter()
settings = get_settings()


def _cookie_params() -> dict:
    """Returns consistent cookie parameters for set and delete operations."""
    params: dict = {
        "httponly": True,
        "secure": settings.ENVIRONMENT.lower() == "production",
        "samesite": "lax",
        "path": "/",
    }
    # Only set domain for real domain names (Chrome explicitly rejects Domain=localhost)
    if settings.COOKIE_DOMAIN and settings.COOKIE_DOMAIN.lower() not in ("localhost", "127.0.0.1", ""):
        params["domain"] = settings.COOKIE_DOMAIN
    return params


def set_auth_cookies(request: Request, response: Response, access_token: str, refresh_token: str):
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
async def google_login(request: Request, request_data: GoogleLoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    user, access_token, refresh_token = await authenticate_google_user(request_data.token, db)
    set_auth_cookies(request, response, access_token, refresh_token)
    return {"message": "Successfully logged in", "user": user, "access_token": access_token, "refresh_token": refresh_token}


@router.post("/jwt/login", response_model=LoginResponse)
@limiter.limit("10/minute")
async def jwt_login(request: Request, request_data: JWTLoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    user, access_token, refresh_token = await authenticate_jwt_user(request_data.email, request_data.password, db, request)
    set_auth_cookies(request, response, access_token, refresh_token)
    return {"message": "Successfully logged in", "user": user, "access_token": access_token, "refresh_token": refresh_token}


@router.post("/forgot-password")
@limiter.limit("5/minute")
async def forgot_password(request: Request, request_data: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    result = await reset_organization_password(request_data.email, db, request)
    return result


@router.post("/change-password")
@limiter.limit("5/minute")
async def change_password(
    request: Request,
    request_data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await change_user_password(current_user, request_data.old_password, request_data.new_password, db, request)
    return result


@router.post("/send-verification-code")
@limiter.limit("5/minute")
async def send_email_code(request: Request, request_data: SendVerificationCodeRequest, db: AsyncSession = Depends(get_db)):
    result = await send_verification_code(request_data.email, db)
    return result


@router.post("/jwt/register/organization", response_model=OrgRegistrationResponse)
@limiter.limit("5/minute")
async def org_register(request: Request, request_data: OrgRegistrationRequest, db: AsyncSession = Depends(get_db)):
    await register_organization(request_data, db, request)
    return OrgRegistrationResponse(
        message="Organization registered successfully. Your account is pending administrator review and approval.",
        org_name=request_data.org_name,
        verification_email=request_data.verification_email,
    )

@router.post("/jwt/upload-logo")
@limiter.limit("5/minute")
async def upload_logo(request: Request, file: UploadFile = File(...)):
    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="File must be an image")
    
    # Let the service compress and upload
    result = await upload_file_to_r2(file, folder_name="logos")
    
    return {"url": result["secure_url"]}

@router.put("/organization", response_model=UserResponse)
@limiter.limit("10/minute")
async def update_org_profile(
    request: Request,
    request_data: UpdateOrganizationRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    updated_user = await update_organization_profile(current_user, request_data, db, request)
    return updated_user

@router.post("/refresh", response_model=LoginResponse)
@limiter.limit("10/minute")
async def refresh_token(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = None,
    db: AsyncSession = Depends(get_db)
):
    token = (
        (body.refresh_token if body and body.refresh_token else None)
        or request.cookies.get("refresh_token")
        or request.headers.get("X-Refresh-Token")
        or request.headers.get("x-refresh-token")
    )
    if not token:
        raise HTTPException(status_code=401, detail="Refresh token missing")

    # Check if this token has been blocklisted (logged out or rotated)
    token_hash = _hash_token(token)
    result = await db.execute(select(TokenBlocklist).filter(TokenBlocklist.jti == token_hash))
    blocked = result.scalars().first()
    if blocked:
        # Allow a 30-second concurrency grace window for token rotation race conditions (e.g. concurrent in-flight requests)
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
                if user and user.is_active:
                    new_access_token = create_access_token(subject=str(user.id))
                    new_refresh_token = create_refresh_token(subject=str(user.id))
                    set_auth_cookies(request, response, new_access_token, new_refresh_token)
                    return {"message": "Successfully refreshed token", "user": user, "access_token": new_access_token, "refresh_token": new_refresh_token}

        raise HTTPException(status_code=401, detail="Token has been revoked")

    user, new_access_token, new_refresh_token = await refresh_user_token(token, db)

    # Blocklist the old refresh token so it can't be reused
    db.add(TokenBlocklist(jti=token_hash))
    await db.commit()

    # Probabilistically clean up expired tokens from the blocklist
    from app.shared.services.token_cleanup_service import maybe_cleanup_blocklist
    await maybe_cleanup_blocklist(db)

    set_auth_cookies(request, response, new_access_token, new_refresh_token)
    return {"message": "Successfully refreshed token", "user": user, "access_token": new_access_token, "refresh_token": new_refresh_token}


@router.post("/logout")
@limiter.limit("10/minute")
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    # Blocklist the current refresh token so it can never be reused
    token = request.cookies.get("refresh_token")
    if token:
        token_hash = _hash_token(token)
        result = await db.execute(select(TokenBlocklist).filter(TokenBlocklist.jti == token_hash))
        existing = result.scalars().first()
        if not existing:
            db.add(TokenBlocklist(jti=token_hash))
            await db.commit()

    # Delete cookies with matching attributes
    params = _cookie_params()
    response.delete_cookie(key="access_token", **params)
    response.delete_cookie(key="refresh_token", **params)
    
    public_params = params.copy()
    public_params["httponly"] = False
    response.delete_cookie(key="logged_in", **public_params)
    return {"message": "Successfully logged out"}


@router.delete("/account")
@limiter.limit("5/minute")
async def delete_account(
    request: Request,
    response: Response,
    request_data: DeleteAccountRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await delete_user_account(current_user, request_data, db, request)

    # Clear auth cookies upon deletion
    params = _cookie_params()
    response.delete_cookie(key="access_token", **params)
    response.delete_cookie(key="refresh_token", **params)
    public_params = params.copy()
    public_params["httponly"] = False
    response.delete_cookie(key="logged_in", **public_params)

    return result


@router.get("/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    return current_user


@router.get("/token-budget")
async def get_token_budget(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.shared.services.token_budget_service import token_budget_service
    is_allowed, used, budget = await token_budget_service.check_budget(db, current_user.id)
    percentage = min(100.0, round((used / budget * 100.0), 1)) if budget > 0 else 0.0
    return {
        "used_tokens": used,
        "daily_budget": budget,
        "percentage": percentage,
        "is_locked": not is_allowed
    }


@router.post("/contact-support")
@limiter.limit("5/minute")
async def contact_support(
    request: Request,
    data: ContactSupportRequest,
    db: AsyncSession = Depends(get_db),
):
    from app.shared.services.email_service import send_support_inquiry_email
    from app.shared.services.notification_service import create_notification
    from app.common.enums import NotificationType
    from app.models.user import User
    from app.models.organization import Organization

    user_email = data.email.strip().lower()
    subject = data.subject.strip()
    msg = data.message.strip()

    # Look up user or organization if exists
    user_res = await db.execute(select(User).filter(User.email == user_email))
    user_obj = user_res.scalars().first()
    
    sender_user_id = user_obj.id if user_obj else None
    org_id = user_obj.organization_id if user_obj and user_obj.organization_id else None
    if not org_id:
        org_res = await db.execute(select(Organization).filter(Organization.verification_email == user_email))
        org_obj = org_res.scalars().first()
        if org_obj:
            org_id = org_obj.id

    # Create notification record in database
    await create_notification(
        db=db,
        type=NotificationType.SUPPORT_INQUIRY,
        title=f"Support Inquiry: {subject}",
        message=msg,
        data={
            "sender_email": user_email,
            "subject": subject,
            "from_user_email": user_email,
        },
        sender_user_id=sender_user_id,
        organization_id=org_id,
    )

    try:
        await send_support_inquiry_email(
            from_user_email=user_email,
            inquiry_subject=subject,
            message=msg,
        )
    except Exception:
        pass

    return {"message": "Support request submitted successfully"}


@router.get("/notifications")
async def get_user_notifications(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get all received notifications for the current user."""
    from app.shared.services.notification_service import get_user_inbox
    return await get_user_inbox(db=db, user_id=current_user.id)


@router.delete("/notifications/{notification_id}")
async def delete_user_notification_endpoint(
    notification_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Delete a notification from the user's inbox."""
    import uuid as uuid_module
    from app.shared.services.notification_service import delete_user_notification
    try:
        nid = uuid_module.UUID(notification_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid notification ID")
    await delete_user_notification(db=db, user_id=current_user.id, notification_id=nid)
    return {"message": "Notification deleted"}
