from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException, Request
from app.models.user import User
from app.models.user_connector import UserConnector
from app.models.security_audit import SecurityAuditLog
from app.common.enums import Provider, OrgUserRole
from app.security.jwt_handler import create_access_token, create_refresh_token
from app.shared.services.auth_service import verify_password

# Constant dummy bcrypt hash for timing attack mitigation
DUMMY_BCRYPT_HASH = "$2b$12$e8Yy8sQy2qQ3F5l8L6s5OeZ6OaI1cM2lY6s5OeZ6OaI1cM2lY6s5O"


async def authenticate_admin_user(email: str, password: str, db: AsyncSession, request: Request | None = None):
    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    async def log_admin_audit(event_type: str):
        db.add(SecurityAuditLog(
            user_email=email,
            event_type=event_type,
            ip_address=ip_address,
            user_agent=user_agent
        ))
        await db.commit()

    normalized_email = email.strip().lower()
    result = await db.execute(
        select(User).filter(User.email == normalized_email)
    )
    user = result.scalars().first()

    # If user doesn't exist, run dummy hash check to prevent timing-based user enumeration
    if not user:
        verify_password(password, DUMMY_BCRYPT_HASH)
        await log_admin_audit("ADMIN_LOGIN_FAILED_UNKNOWN_USER")
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")

    # If user is not super_admin, still verify against dummy hash and return generic 401
    if user.role != OrgUserRole.SUPER_ADMIN:
        verify_password(password, DUMMY_BCRYPT_HASH)
        await log_admin_audit("ADMIN_LOGIN_NON_ADMIN_ROLE_ATTEMPT")
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")

    # If user is deactivated
    if not user.is_active:
        verify_password(password, DUMMY_BCRYPT_HASH)
        await log_admin_audit("ADMIN_LOGIN_DEACTIVATED_ACCOUNT")
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")

    # Query password connector
    result_connector = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    connector = result_connector.scalars().first()

    if not connector or not connector.password_hash:
        verify_password(password, DUMMY_BCRYPT_HASH)
        await log_admin_audit("ADMIN_LOGIN_FAILED_NO_CREDENTIALS")
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")

    # Constant-time bcrypt check
    is_valid_password = verify_password(password, connector.password_hash)
    if not is_valid_password:
        await log_admin_audit("ADMIN_LOGIN_FAILED_WRONG_PASSWORD")
        raise HTTPException(status_code=401, detail="Invalid administrator credentials")

    # Authentication succeeded
    await log_admin_audit("ADMIN_LOGIN_SUCCESS")
    access_token = create_access_token(subject=str(user.id))
    refresh_token = create_refresh_token(subject=str(user.id))

    return user, access_token, refresh_token
