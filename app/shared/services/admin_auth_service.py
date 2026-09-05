import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from fastapi import HTTPException, Request
from app.models.user import User
from app.models.user_connector import UserConnector
from app.models.security_audit import SecurityAuditLog
from app.common.enums import Provider, OrgUserRole
from app.core.config import get_settings
from app.security.jwt_handler import create_access_token, create_refresh_token
from app.shared.services.auth_service import verify_password, get_password_hash

logger = logging.getLogger(__name__)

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


async def seed_default_admin_if_empty(db: AsyncSession) -> None:
    """
    Idempotent startup seeder:
    Checks if a SUPER_ADMIN exists. If none exists, seeds the default super administrator
    using credentials specified in ADMIN_EMAIL and ADMIN_PASSWORD from .env.
    """
    settings = get_settings()
    admin_email = getattr(settings, "ADMIN_EMAIL", "").strip().lower()
    admin_password = getattr(settings, "ADMIN_PASSWORD", "")

    if not admin_email or not admin_password:
        logger.debug("[Admin Seeder] ADMIN_EMAIL or ADMIN_PASSWORD not configured in .env. Skipping admin auto-seed.")
        return

    try:
        # Check if any SUPER_ADMIN already exists
        super_admin_res = await db.execute(
            select(User).filter(User.role == OrgUserRole.SUPER_ADMIN)
        )
        existing_admin = super_admin_res.scalars().first()
        if existing_admin:
            return

        logger.info(f"[Admin Seeder] No super admin found. Initializing super administrator from .env ({admin_email})...")

        # Check if user with that email already exists
        user_res = await db.execute(select(User).filter(User.email == admin_email))
        user = user_res.scalars().first()

        if not user:
            user = User(
                email=admin_email,
                full_name="Super Administrator",
                role=OrgUserRole.SUPER_ADMIN,
                is_active=True,
            )
            db.add(user)
            await db.commit()
            await db.refresh(user)
        else:
            user.role = OrgUserRole.SUPER_ADMIN
            user.is_active = True
            db.add(user)
            await db.commit()
            await db.refresh(user)

        # Ensure JWT connector
        conn_res = await db.execute(
            select(UserConnector).filter(
                UserConnector.user_id == user.id,
                UserConnector.provider == Provider.JWT,
            )
        )
        connector = conn_res.scalars().first()
        hashed_pw = get_password_hash(admin_password)

        if connector:
            connector.password_hash = hashed_pw
            db.add(connector)
        else:
            connector = UserConnector(
                user_id=user.id,
                provider=Provider.JWT,
                provider_id=admin_email,
                password_hash=hashed_pw,
            )
            db.add(connector)

        await db.commit()
        logger.info(f"[Admin Seeder] Successfully initialized super administrator: {admin_email}")
    except Exception as e:
        logger.error(f"[Admin Seeder] Failed to seed default super administrator: {e}")
        await db.rollback()
