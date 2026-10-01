import hashlib
from datetime import datetime, timezone
from sqlalchemy.dialects.postgresql import insert as pg_insert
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
    PersonalRegistrationRequest,
    JWTLoginRequest,
    SendVerificationCodeRequest,
    ForgotPasswordRequest,
    ChangePasswordRequest,
    UpdateOrganizationRequest,
    DeleteAccountRequest,
    ContactSupportRequest,
    RefreshTokenRequest,
    UserProvidersResponse,
    SetPasswordRequest,
    LinkGoogleRequest,
    ChangeEmailRequestCodeRequest,
    ChangeEmailVerifyRequest,
    GoogleChangeEmailRequest,
    VerifyCurrentGoogleRequest,
    VerifyCurrentEmailCodeRequest,
    RelinkTicketResponse
)
from app.common.enums import Provider
from app.shared.services.auth_service import (
    authenticate_google_user,
    refresh_user_token,
    authenticate_jwt_user,
    register_personal_user,
    register_organization,
    reset_password,
    change_user_password,
    update_organization_profile,
    delete_user_account,
    get_user_providers,
    unlink_user_provider,
    set_user_password,
    link_user_google,
    request_change_email_code,
    verify_and_change_email,
    change_email_via_google,
    verify_current_google_identity,
    request_current_email_verification_code,
    verify_current_email_code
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


def extract_root_domain(host_or_url: str) -> str | None:
    """Extracts base root domain for cross-subdomain cookies."""
    if settings.COOKIE_DOMAIN and settings.COOKIE_DOMAIN.lower() not in ("localhost", "127.0.0.1", ""):
        return settings.COOKIE_DOMAIN.lstrip(".")
    if not host_or_url:
        return None
    # Strip scheme, path, and port
    host = host_or_url.split("://")[-1].split("/")[0].split(":")[0].lower()
    if not host or host in ("localhost", "127.0.0.1", "") or host.endswith(".localhost"):
        return None
    parts = host.split(".")
    if len(parts) <= 1:
        return None
    if len(parts) == 2:
        return host
    second_level_tlds = {"co", "com", "org", "net", "edu", "gov", "ac"}
    if len(parts) >= 3 and parts[-2] in second_level_tlds:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _cookie_params(request: Request | None = None) -> dict:
    """Returns consistent cookie parameters for set and delete operations with strict Secure flag enforcement."""
    is_dev = settings.ENVIRONMENT.lower() == "development"
    is_https = request is not None and (
        request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    )
    enforce_secure = not is_dev or is_https

    # For cross-site HTTPS requests (e.g. Vercel frontend talking to ngrok/API), SameSite=None is required
    samesite_mode = "none" if enforce_secure else "lax"

    params: dict = {
        "httponly": True,
        "secure": enforce_secure,
        "samesite": samesite_mode,
        "path": "/",
    }
    # Only set domain for real domain names; host-only cookies (domain=None) for ngrok/localhost
    domain = None
    if settings.COOKIE_DOMAIN and settings.COOKIE_DOMAIN.lower() not in ("localhost", "127.0.0.1", ""):
        domain = settings.COOKIE_DOMAIN
    elif request is not None:
        backend_host = request.headers.get("host", "").lower()
        if "learny-labs.com" in backend_host:
            domain = "learny-labs.com"
        elif "lvh.me" in backend_host:
            domain = "lvh.me"

    if domain:
        params["domain"] = domain
    return params


def set_auth_cookies(request: Request, response: Response, access_token: str, refresh_token: str):
    params = _cookie_params(request)
    response.set_cookie(
        key="access_token",
        value=access_token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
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


def clear_auth_cookies(request: Request, response: Response):
    """Thoroughly deletes all auth-related cookies across domain, dot-domain, and host-only."""
    params = _cookie_params(request)
    domain = params.get("domain")
    cookie_keys = [
        "access_token",
        "refresh_token",
        "logged_in",
        "learny_access_token",
        "learny_refresh_token",
    ]

    domains_to_clear: list[str | None] = [None]  # Host-only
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



def _hash_token(token: str) -> str:
    """Hash a token for safe storage in the blocklist."""
    return hashlib.sha256(token.encode()).hexdigest()


@router.post("/google/login", response_model=LoginResponse)
@limiter.limit("15/minute;60/hour")
async def google_login(request: Request, request_data: GoogleLoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    user, access_token, refresh_token = await authenticate_google_user(request_data.token, db)
    set_auth_cookies(request, response, access_token, refresh_token)
    return {"message": "Successfully logged in", "user": user, "access_token": access_token, "refresh_token": None}


@router.post("/jwt/login", response_model=LoginResponse)
@limiter.limit("10/minute;50/hour")
async def jwt_login(request: Request, request_data: JWTLoginRequest, response: Response, db: AsyncSession = Depends(get_db)):
    user, access_token, refresh_token = await authenticate_jwt_user(request_data.email, request_data.password, db, request)
    set_auth_cookies(request, response, access_token, refresh_token)
    return {"message": "Successfully logged in", "user": user, "access_token": access_token, "refresh_token": None}


@router.post("/forgot-password")
@limiter.limit("3/minute;10/hour;25/day")
async def forgot_password(request: Request, request_data: ForgotPasswordRequest, db: AsyncSession = Depends(get_db)):
    result = await reset_password(request_data.email, db, request)
    return result


@router.post("/change-password")
@limiter.limit("5/minute;15/hour")
async def change_password(
    request: Request,
    request_data: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await change_user_password(current_user, request_data.old_password, request_data.new_password, db, request)
    return result


@router.post("/send-verification-code")
@limiter.limit("3/minute;10/hour;25/day")
async def send_email_code(request: Request, request_data: SendVerificationCodeRequest, db: AsyncSession = Depends(get_db)):
    result = await send_verification_code(request_data.email, db, request)
    return result


@router.post("/jwt/register/personal", response_model=LoginResponse)
@limiter.limit("5/minute;15/hour;30/day")
async def personal_register(
    request: Request,
    request_data: PersonalRegistrationRequest,
    response: Response,
    db: AsyncSession = Depends(get_db)
):
    user, access_token, refresh_token = await register_personal_user(request_data, db, request)
    set_auth_cookies(request, response, access_token, refresh_token)
    return {"message": "Account registered successfully", "user": user, "access_token": access_token, "refresh_token": None}


@router.post("/jwt/register/organization", response_model=OrgRegistrationResponse)
@limiter.limit("5/minute;15/hour;30/day")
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
        raise HTTPException(status_code=400, detail="File must be an image (PNG, JPG, WEBP).")
    
    file_bytes = await file.read()
    await file.seek(0)

    if len(file_bytes) > 2 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Logo file size must not exceed 2MB.")

    from app.core.file_validation import validate_upload_file
    validate_upload_file(file.content_type, len(file_bytes), file.filename, file_bytes=file_bytes)
    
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
@limiter.limit("60/minute")
async def refresh_token(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = None,
    db: AsyncSession = Depends(get_db)
):
    token = (
        (body.refresh_token if body and body.refresh_token else None)
        or request.cookies.get("refresh_token")
        or request.cookies.get("learny_refresh_token")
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
                    return {"message": "Successfully refreshed token", "user": user, "access_token": new_access_token, "refresh_token": None}

        raise HTTPException(status_code=401, detail="Token has been revoked")

    user, new_access_token, new_refresh_token = await refresh_user_token(token, db)

    # Blocklist the old refresh token so it can't be reused.
    # Use INSERT ... ON CONFLICT DO NOTHING to safely handle concurrent refresh
    # calls that race to blocklist the same JTI (prevents UniqueViolationError 500s).
    await db.execute(
        pg_insert(TokenBlocklist)
        .values(jti=token_hash, blocked_at=datetime.now(timezone.utc))
        .on_conflict_do_nothing(index_elements=["jti"])
    )
    await db.commit()

    # Probabilistically clean up expired tokens from the blocklist
    from app.shared.services.token_cleanup_service import maybe_cleanup_blocklist
    await maybe_cleanup_blocklist(db)

    set_auth_cookies(request, response, new_access_token, new_refresh_token)
    return {"message": "Successfully refreshed token", "user": user, "access_token": new_access_token, "refresh_token": None}


@router.post("/logout")
@limiter.limit("60/minute")
async def logout(
    request: Request,
    response: Response,
    body: RefreshTokenRequest | None = None,
    db: AsyncSession = Depends(get_db)
):
    raw_tokens: list[str] = []
    
    # 1. Access token from Authorization header
    auth_header = request.headers.get("Authorization") or request.headers.get("authorization")
    if auth_header and auth_header.startswith("Bearer "):
        raw_tokens.append(auth_header.split(" ", 1)[1].strip())

    # 2. Access and refresh tokens from cookies
    for cookie_name in ("access_token", "refresh_token", "learny_access_token", "learny_refresh_token"):
        c_val = request.cookies.get(cookie_name)
        if c_val:
            raw_tokens.append(c_val)

    # 3. Refresh token from body
    if body and body.refresh_token:
        raw_tokens.append(body.refresh_token)

    # Deduplicate tokens into unique hashes so we NEVER add duplicate JTIs to the session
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

    # Delete cookies across all domain scopes and host
    clear_auth_cookies(request, response)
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

    # Clear auth cookies upon deletion across all scopes
    clear_auth_cookies(request, response)

    return result


@router.get("/providers", response_model=UserProvidersResponse)
@limiter.limit("30/minute")
async def get_providers_endpoint(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await get_user_providers(current_user, db)


@router.delete("/providers/{provider}")
@limiter.limit("5/minute;20/hour")
async def unlink_provider_endpoint(
    request: Request,
    provider: Provider,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await unlink_user_provider(current_user, provider, db, request)


@router.post("/set-password")
@limiter.limit("5/minute;15/hour")
async def set_password_endpoint(
    request: Request,
    request_data: SetPasswordRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await set_user_password(current_user, request_data.new_password, db, request)


@router.post("/link-google")
@limiter.limit("5/minute;15/hour")
async def link_google_endpoint(
    request: Request,
    request_data: LinkGoogleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await link_user_google(current_user, request_data.token, db, request)


@router.post("/relink/verify-current-google", response_model=RelinkTicketResponse)
@limiter.limit("5/minute;15/hour;30/day")
async def verify_current_google_endpoint(
    request: Request,
    request_data: VerifyCurrentGoogleRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await verify_current_google_identity(current_user, request_data.token, db, request)


@router.post("/relink/request-current-code")
@limiter.limit("3/minute;10/hour;20/day")
async def request_current_code_endpoint(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await request_current_email_verification_code(current_user, db, request)


@router.post("/relink/verify-current-code", response_model=RelinkTicketResponse)
@limiter.limit("5/minute;15/hour;30/day")
async def verify_current_code_endpoint(
    request: Request,
    request_data: VerifyCurrentEmailCodeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await verify_current_email_code(current_user, request_data.code, db, request)


@router.post("/change-email/request-code")
@limiter.limit("3/minute;10/hour;20/day")
async def change_email_request_code_endpoint(
    request: Request,
    request_data: ChangeEmailRequestCodeRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    return await request_change_email_code(
        current_user, request_data.new_email, db, request, relink_ticket=request_data.relink_ticket
    )


@router.post("/change-email/verify")
@limiter.limit("5/minute;15/hour;30/day")
async def change_email_verify_endpoint(
    request: Request,
    response: Response,
    request_data: ChangeEmailVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await verify_and_change_email(
        current_user,
        request_data.new_email,
        request_data.verification_code,
        db,
        request,
        relink_ticket=request_data.relink_ticket,
        new_password=request_data.new_password
    )
    access_token = create_access_token(subject=str(current_user.id))
    refresh_token = create_refresh_token(subject=str(current_user.id))
    set_auth_cookies(request, response, access_token, refresh_token)
    return result


@router.post("/change-email/google")
@limiter.limit("5/minute;15/hour;30/day")
async def change_email_google_endpoint(
    request: Request,
    response: Response,
    request_data: GoogleChangeEmailRequest,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    result = await change_email_via_google(
        current_user, request_data.token, db, request, relink_ticket=request_data.relink_ticket
    )
    access_token = create_access_token(subject=str(current_user.id))
    refresh_token = create_refresh_token(subject=str(current_user.id))
    set_auth_cookies(request, response, access_token, refresh_token)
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
@limiter.limit("2/minute;6/hour;20/day")
async def contact_support(
    request: Request,
    data: ContactSupportRequest,
    db: AsyncSession = Depends(get_db),
):
    from app.shared.services.support_service import submit_help_report
    return await submit_help_report(
        db=db,
        email=data.email,
        subject=data.subject,
        message=data.message,
        honeypot=data.honeypot,
    )



@router.get("/notifications")
async def get_user_notifications(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get all received notifications for the current user."""
    from app.shared.services.notification_service import get_user_inbox
    return await get_user_inbox(db=db, user_id=current_user.id)


@router.get("/notifications/unread-count")
async def get_user_unread_count_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Get unread notifications count for current user."""
    from app.shared.services.notification_service import get_user_unread_count
    count = await get_user_unread_count(db=db, user_id=current_user.id)
    return {"unread_count": count}


@router.post("/notifications/read-all")
async def mark_all_user_notifications_read_endpoint(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark all notifications received by user as read."""
    from app.shared.services.notification_service import mark_all_user_notifications_read
    await mark_all_user_notifications_read(db=db, user_id=current_user.id)
    return {"message": "All notifications marked as read"}


@router.patch("/notifications/{notification_id}/read")
async def mark_user_notification_read_endpoint(
    notification_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """Mark a single notification as read."""
    import uuid as uuid_module
    from app.shared.services.notification_service import mark_user_notification_read
    try:
        nid = uuid_module.UUID(notification_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid notification ID")
    await mark_user_notification_read(db=db, user_id=current_user.id, notification_id=nid)
    return {"message": "Notification marked as read"}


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


@router.get("/unsubscribe")
async def unsubscribe_get_endpoint(
    request: Request,
    email: str,
    token: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    Handles user clicking the unsubscribe link in a web browser.
    Verifies cryptographic HMAC signature so attackers cannot unsubscribe other users.
    Records the unsubscription in SecurityAuditLog and renders a sleek confirmation page.
    """
    from fastapi.responses import HTMLResponse
    from app.models.security_audit import SecurityAuditLog
    from app.security.jwt_handler import verify_unsubscribe_token

    clean_email = email.strip().lower()

    if not token or not verify_unsubscribe_token(clean_email, token):
        error_html = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Invalid Link — Learny Labs</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <style>
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
      background-color: #09090b;
      color: #fafafa;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
      padding: 24px;
    }
    .card {
      background-color: #18181b;
      border: 1px solid rgba(239, 68, 68, 0.2);
      border-radius: 12px;
      padding: 40px 32px;
      max-width: 460px;
      width: 100%;
      text-align: center;
      box-shadow: 0 10px 25px rgba(0, 0, 0, 0.3);
    }
    .icon {
      width: 48px;
      height: 48px;
      margin: 0 auto 20px auto;
      border-radius: 50%;
      background: rgba(239, 68, 68, 0.12);
      color: #ef4444;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 22px;
    }
    h1 {
      font-size: 20px;
      font-weight: 700;
      letter-spacing: -0.01em;
      margin-bottom: 10px;
      color: #fafafa;
    }
    p {
      font-size: 14px;
      color: #a1a1aa;
      line-height: 1.6;
      margin-bottom: 24px;
    }
    .btn {
      display: inline-block;
      background-color: #fafafa;
      color: #09090b;
      text-decoration: none;
      padding: 11px 24px;
      border-radius: 8px;
      font-weight: 600;
      font-size: 13px;
      transition: opacity 0.15s ease;
    }
    .btn:hover {
      opacity: 0.9;
    }
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">⚠️</div>
    <h1>Invalid or Expired Link</h1>
    <p>This unsubscribe request could not be authenticated. You cannot unsubscribe or modify email settings on behalf of another user.</p>
    <a href="https://learny-labs.com" class="btn">Return to Learny Labs &rarr;</a>
  </div>
</body>
</html>
"""
        return HTMLResponse(content=error_html, status_code=400)

    client_ip = request.client.host if request.client else "unknown"
    user_agent = request.headers.get("user-agent", "browser")

    # Record unsubscription
    audit = SecurityAuditLog(
        user_email=clean_email,
        event_type="EMAIL_UNSUBSCRIBED",
        ip_address=client_ip,
        user_agent=user_agent[:255] if user_agent else None,
    )
    db.add(audit)
    await db.commit()

    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <title>Unsubscribed — Learny Labs</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    body {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
      background-color: #09090b;
      color: #fafafa;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
      padding: 24px;
    }}
    .card {{
      background-color: #18181b;
      border: 1px solid #27272a;
      border-radius: 12px;
      padding: 40px 32px;
      max-width: 460px;
      width: 100%;
      text-align: center;
      box-shadow: 0 10px 25px rgba(0, 0, 0, 0.3);
    }}
    .icon {{
      width: 48px;
      height: 48px;
      margin: 0 auto 20px auto;
      border-radius: 50%;
      background: #27272a;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 20px;
    }}
    h1 {{
      font-size: 20px;
      font-weight: 700;
      letter-spacing: -0.01em;
      margin-bottom: 10px;
      color: #fafafa;
    }}
    p {{
      font-size: 14px;
      color: #a1a1aa;
      line-height: 1.6;
      margin-bottom: 24px;
    }}
    .email-chip {{
      display: inline-block;
      background: #27272a;
      color: #fafafa;
      padding: 4px 10px;
      border-radius: 6px;
      font-size: 13px;
      font-family: monospace;
      margin-bottom: 20px;
    }}
    .btn {{
      display: inline-block;
      background-color: #fafafa;
      color: #09090b;
      text-decoration: none;
      padding: 11px 24px;
      border-radius: 8px;
      font-weight: 600;
      font-size: 13px;
      transition: opacity 0.15s ease;
    }}
    .btn:hover {{
      opacity: 0.9;
    }}
  </style>
</head>
<body>
  <div class="card">
    <div class="icon">✉️</div>
    <h1>You are unsubscribed</h1>
    <p>We've updated your preferences. You will no longer receive platform announcements or non-transactional emails from Learny Labs.</p>
    <div><span class="email-chip">{clean_email}</span></div>
    <a href="https://learny-labs.com" class="btn">Return to Learny Labs &rarr;</a>
  </div>
</body>
</html>
"""
    return HTMLResponse(content=html, status_code=200)


@router.post("/unsubscribe")
async def unsubscribe_post_endpoint(
    request: Request,
    email: str,
    token: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """
    Handles RFC 8058 One-Click HTTP POST requests sent directly by email clients (Gmail, Apple Mail)
    or client-side preference page requests.
    Verifies cryptographic HMAC token before executing.
    """
    from app.models.security_audit import SecurityAuditLog
    from app.security.jwt_handler import verify_unsubscribe_token

    clean_email = email.strip().lower()

    if not token or not verify_unsubscribe_token(clean_email, token):
        raise HTTPException(
            status_code=400,
            detail="Invalid or forged unsubscribe token. You cannot modify preferences for another user."
        )

    client_ip = request.client.host if request.client else "unknown"
    user_agent = request.headers.get("user-agent", "RFC8058-OneClick")

    audit = SecurityAuditLog(
        user_email=clean_email,
        event_type="EMAIL_UNSUBSCRIBED",
        ip_address=client_ip,
        user_agent=f"OneClick-RFC8058: {user_agent[:200]}",
    )
    db.add(audit)
    await db.commit()

    return {"unsubscribed": True, "email": clean_email}
