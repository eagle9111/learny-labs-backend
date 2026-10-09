import logging
from datetime import datetime, timedelta, timezone
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from fastapi import HTTPException, Request
from google.oauth2 import id_token
from google.auth.transport import requests
from app.core.config import get_settings
from app.security.jwt_handler import (
    create_access_token,
    create_refresh_token,
    verify_token,
    create_relink_ticket,
    verify_relink_ticket,
)
from app.models.user import User

from app.models.user_connector import UserConnector
from app.models.payment_transaction import PaymentTransaction
from app.common.enums import Provider, OrgUserRole, PaymentStatus
import bcrypt
from app.models.organization import Organization
from app.models.security_audit import SecurityAuditLog
from app.schemas.auth_schema import (
    OrgRegistrationRequest,
    PersonalRegistrationRequest,
    UpdateOrganizationRequest,
    DeleteAccountRequest,
)

logger = logging.getLogger(__name__)
settings = get_settings()

async def check_global_user_limit(db: AsyncSession) -> None:
    """
    Ensures the total count of paying users (active users who have completed at least
    one successful payment transaction) does not exceed the configured MAX_GLOBAL_USERS limit.
    """
    current_settings = get_settings()
    limit = getattr(current_settings, "MAX_GLOBAL_USERS", 0)
    if limit <= 0:
        return

    count_result = await db.execute(
        select(func.count(func.distinct(PaymentTransaction.user_id)))
        .join(User, User.id == PaymentTransaction.user_id)
        .where(
            PaymentTransaction.status == PaymentStatus.SUCCESS.value,
            User.role != OrgUserRole.SUPER_ADMIN,
            User.is_active.is_(True),
        )
    )
    current_count = count_result.scalar() or 0
    if current_count >= limit:
        raise HTTPException(
            status_code=403,
            detail="We have reached our early access capacity for this launch phase! We are scaling infrastructure quickly — contact our team to request priority access or join the upcoming wave."
        )

def verify_password(plain_password: str, hashed_password: str) -> bool:
    try:
        password_bytes = plain_password.encode('utf-8')[:72]
        hashed_bytes = hashed_password.encode('utf-8')
        return bcrypt.checkpw(password_bytes, hashed_bytes)
    except Exception:
        return False

def get_password_hash(password: str) -> str:
    password_bytes = password.encode('utf-8')[:72]
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password_bytes, salt).decode('utf-8')

async def authenticate_google_user(token: str, db: AsyncSession):
    try:
        # Verify Google token
        idinfo = id_token.verify_oauth2_token(
            token, requests.Request(), settings.GOOGLE_CLIENT_ID
        )

        email = idinfo.get("email")
        google_id = idinfo.get("sub")
        full_name = idinfo.get("name")
        pic = idinfo.get("picture")

        if not email or not google_id:
            raise HTTPException(status_code=400, detail="Invalid Google token payload")

        # Check if connector exists
        result = await db.execute(
            select(UserConnector).filter(
                UserConnector.provider == Provider.GOOGLE,
                UserConnector.provider_id == google_id
            )
        )
        connector = result.scalars().first()

        if connector:
            result_user = await db.execute(
                select(User).options(selectinload(User.organization)).filter(User.id == connector.user_id)
            )
            user = result_user.scalars().first()
            if not user:
                raise HTTPException(status_code=404, detail="User associated with this account no longer exists")
        else:
            # Check if user exists by email (if they logged in another way before)
            result = await db.execute(
                select(User).options(selectinload(User.organization)).filter(User.email == email)
            )
            user = result.scalars().first()
            if not user:
                await check_global_user_limit(db)
                # Create new user
                user = User(
                    email=email,
                    full_name=full_name,
                    pic=pic
                )
                db.add(user)
                await db.commit()
                await db.refresh(user)

            # Create connector
            new_connector = UserConnector(
                user_id=user.id,
                provider=Provider.GOOGLE,
                provider_id=google_id
            )
            db.add(new_connector)
            await db.commit()
            
            result_reloaded = await db.execute(
                select(User).options(selectinload(User.organization)).filter(User.id == user.id)
            )
            user = result_reloaded.scalars().first()

        if not user:
            raise HTTPException(status_code=404, detail="User not found")

        if not user.is_active:
            if user.role == OrgUserRole.STUDENT:
                detail_msg = "Your student account has been disabled. Please contact your organization administrator."
            elif user.role == OrgUserRole.ORG_OWNER:
                detail_msg = f"Your organization account is disabled. Please contact support at {settings.SUPPORT_EMAIL}."
            else:
                detail_msg = f"Your account has been deactivated. Please contact support at {settings.SUPPORT_EMAIL}."
            raise HTTPException(status_code=403, detail=detail_msg)

        # Generate JWT tokens
        access_token = create_access_token(subject=str(user.id))
        refresh_token = create_refresh_token(subject=str(user.id))

        return user, access_token, refresh_token

    except ValueError as e:
        logger.error(f"[AUTH ERROR] Google token verification failed: {e}")
        raise HTTPException(status_code=401, detail=f"Invalid token: {str(e)}")

async def refresh_user_token(refresh_token: str, db: AsyncSession):
    user_id = verify_token(refresh_token, is_refresh=True)
    if not user_id:
        raise HTTPException(status_code=401, detail="Invalid or expired refresh token")

    result = await db.execute(
        select(User).options(selectinload(User.organization)).filter(User.id == user_id)
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if not user.is_active:
        if user.role == OrgUserRole.STUDENT:
            detail_msg = "Your student account has been disabled. Please contact your organization administrator."
        elif user.role == OrgUserRole.ORG_OWNER:
            detail_msg = f"Your organization account is disabled. Please contact support at {settings.SUPPORT_EMAIL}."
        else:
            detail_msg = f"Your account has been deactivated. Please contact support at {settings.SUPPORT_EMAIL}."
        raise HTTPException(status_code=403, detail=detail_msg)

    access_token = create_access_token(subject=str(user.id))
    new_refresh_token = create_refresh_token(subject=str(user.id))

    return user, access_token, new_refresh_token

async def authenticate_jwt_user(email: str, password: str, db: AsyncSession, request: Request | None = None):
    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    async def log_audit(event_type: str):
        db.add(SecurityAuditLog(
            user_email=email,
            event_type=event_type,
            ip_address=ip_address,
            user_agent=user_agent
        ))
        await db.commit()

    result = await db.execute(
        select(User).options(
            selectinload(User.organization),
            selectinload(User.member_of_organization)
        ).filter(User.email == email)
    )
    user = result.scalars().first()
    if not user:
        await log_audit("LOGIN_FAILED")
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
    if not user.is_active:
        await log_audit("LOGIN_DISABLED_ACCOUNT")
        if user.role == OrgUserRole.STUDENT:
            detail_msg = "Your student account has been disabled. Please contact your organization administrator."
        elif user.role == OrgUserRole.ORG_OWNER:
            detail_msg = f"Your organization account has been disabled. Please contact support at {settings.SUPPORT_EMAIL}."
        else:
            detail_msg = f"Your account has been deactivated. Please contact support at {settings.SUPPORT_EMAIL}."
        raise HTTPException(status_code=403, detail=detail_msg)

    # Check unverified / pending / rejected organization status
    if user.role == OrgUserRole.ORG_OWNER and user.organization:
        if user.organization.is_rejected:
            await log_audit("LOGIN_REJECTED_ORGANIZATION")
            detail_msg = "Your organization registration was not approved. Please contact support if you wish to submit an appeal."
            raise HTTPException(status_code=403, detail=detail_msg)
        elif not user.organization.is_verified:
            await log_audit("LOGIN_UNVERIFIED_ORGANIZATION")
            raise HTTPException(
                status_code=403,
                detail="Your organization registration is currently pending administrator approval."
            )

    if user.role == OrgUserRole.STUDENT and user.member_of_organization and not user.member_of_organization.is_verified:
        await log_audit("LOGIN_UNVERIFIED_ORGANIZATION")
        raise HTTPException(
            status_code=403,
            detail="Your organization has been deactivated. Please contact your organization administrator."
        )
    
    result = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    connector = result.scalars().first()
    
    if not connector or not connector.password_hash:
        await log_audit("LOGIN_FAILED")
        raise HTTPException(status_code=401, detail="Invalid email or password")
        
    if not verify_password(password, connector.password_hash):
        await log_audit("LOGIN_FAILED")
        raise HTTPException(status_code=401, detail="Invalid email or password")

    # If the user is authenticating with a temporary password from reset_password, enforce 10-minute expiry
    latest_reset_res = await db.execute(
        select(SecurityAuditLog)
        .filter(
            SecurityAuditLog.user_email == user.email,
            SecurityAuditLog.event_type == "PASSWORD_RESET_SUCCESS"
        )
        .order_by(SecurityAuditLog.created_at.desc())
    )
    latest_reset = latest_reset_res.scalars().first()
    if latest_reset:
        latest_change_res = await db.execute(
            select(SecurityAuditLog)
            .filter(
                SecurityAuditLog.user_email == user.email,
                SecurityAuditLog.event_type == "PASSWORD_CHANGED"
            )
            .order_by(SecurityAuditLog.created_at.desc())
        )
        latest_change = latest_change_res.scalars().first()
        if not latest_change or latest_change.created_at < latest_reset.created_at:
            reset_time = latest_reset.created_at
            if reset_time.tzinfo is None:
                reset_time = reset_time.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            if (now - reset_time) > timedelta(minutes=10):
                await log_audit("LOGIN_EXPIRED_TEMP_PASSWORD")
                raise HTTPException(
                    status_code=401,
                    detail="Temporary password has expired (valid for 10 minutes). Please request a new password reset."
                )

    await log_audit("LOGIN_SUCCESS")
    access_token = create_access_token(subject=str(user.id))
    refresh_token = create_refresh_token(subject=str(user.id))
    
    return user, access_token, refresh_token


async def register_personal_user(data: PersonalRegistrationRequest, db: AsyncSession, request: Request | None = None):
    from app.common.enums import OrgUserRole
    from app.shared.services.verification_service import verify_email_code

    normalized_email = data.email.strip().lower()

    # Check if user email already exists
    result = await db.execute(select(User).filter(User.email == normalized_email))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="An account with this email already exists.")

    # Verify the email verification code before inserting any data
    await verify_email_code(normalized_email, data.verification_code, db)

    await check_global_user_limit(db)

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    # Create User
    user = User(
        email=normalized_email,
        full_name=data.full_name.strip(),
        role=OrgUserRole.STUDENT,
        is_active=True
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # Create Connector
    connector = UserConnector(
        user_id=user.id,
        provider=Provider.JWT,
        provider_id=normalized_email,
        password_hash=get_password_hash(data.password)
    )
    db.add(connector)

    # Audit log
    db.add(SecurityAuditLog(
        user_email=normalized_email,
        event_type="REGISTER_PERSONAL_SUCCESS",
        ip_address=ip_address,
        user_agent=user_agent
    ))

    await db.commit()

    result_user = await db.execute(
        select(User).options(selectinload(User.organization)).filter(User.id == user.id)
    )
    user = result_user.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User creation failed")

    access_token = create_access_token(subject=str(user.id))
    refresh_token = create_refresh_token(subject=str(user.id))

    return user, access_token, refresh_token


async def register_organization(data: OrgRegistrationRequest, db: AsyncSession, request: Request | None = None):
    from app.common.enums import OrgUserRole
    from app.shared.services.verification_service import verify_email_code

    normalized_slug = data.org_email_slug.strip().lower()
    normalized_verification_email = data.verification_email.strip().lower()
    full_email = f"{normalized_slug}@learny-labs.com"

    # Check if slug exists in orgs
    result = await db.execute(select(Organization).filter(Organization.org_email_slug == normalized_slug))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="Organization domain/slug already taken")

    # Check if verification email is already registered to another organization or user account
    result = await db.execute(select(Organization).filter(Organization.verification_email == normalized_verification_email))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="This verification email is already registered to an existing organization")

    user_ver_result = await db.execute(select(User).filter(User.email == normalized_verification_email))
    if user_ver_result.scalars().first():
        raise HTTPException(status_code=400, detail="This verification email is already registered to an existing user account")

    # Check if user email exists
    result = await db.execute(select(User).filter(User.email == full_email))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="Organization login email already exists")

    # Verify the email verification code before inserting any data
    await verify_email_code(normalized_verification_email, data.verification_code, db)

    await check_global_user_limit(db)

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    # Create User
    user = User(
        email=full_email,
        full_name=data.personal_name,
        pic=data.logo_url,
        role=OrgUserRole.ORG_OWNER
    )
    db.add(user)
    await db.commit()
    await db.refresh(user)

    # Create Connector
    connector = UserConnector(
        user_id=user.id,
        provider=Provider.JWT,
        provider_id=full_email,
        password_hash=get_password_hash(data.password)
    )
    db.add(connector)

    # Create Organization with unverified (pending review) status
    org = Organization(
        user_id=user.id,
        org_name=data.org_name,
        org_email_slug=data.org_email_slug,
        verification_email=data.verification_email,
        logo_url=data.logo_url,
        website_url=data.website_url,
        is_verified=False,
        max_students=50
    )
    db.add(org)
    await db.commit()
    await db.refresh(org)

    user.organization_id = org.id
    
    # Audit log
    db.add(SecurityAuditLog(
        user_email=full_email,
        event_type="REGISTER_SUCCESS",
        ip_address=ip_address,
        user_agent=user_agent
    ))

    await db.commit()
    
    result_user = await db.execute(
        select(User).options(selectinload(User.organization)).filter(User.id == user.id)
    )
    user = result_user.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User creation failed")

    return user


def _generate_temporary_password(length: int = 12) -> str:
    import secrets
    import string
    uppercase = secrets.choice(string.ascii_uppercase)
    lowercase = secrets.choice(string.ascii_lowercase)
    digit = secrets.choice(string.digits)
    special = secrets.choice("!@#$%^&*")
    all_chars = string.ascii_letters + string.digits + "!@#$%^&*"
    remainder = [secrets.choice(all_chars) for _ in range(length - 4)]
    password_list = [uppercase, lowercase, digit, special] + remainder
    secrets.SystemRandom().shuffle(password_list)
    return "".join(password_list)


async def reset_password(email: str, db: AsyncSession, request: Request | None = None) -> dict:
    from app.shared.services.email_service import send_password_reset_email

    normalized_email = email.strip().lower()
    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    # Find user by either User.email or Organization.verification_email
    result = await db.execute(
        select(User)
        .outerjoin(Organization, Organization.user_id == User.id)
        .options(selectinload(User.organization))
        .filter((User.email == normalized_email) | (Organization.verification_email == normalized_email))
    )
    user = result.scalars().first()

    if not user:
        raise HTTPException(
            status_code=404,
            detail="No account found matching this email address."
        )

    # Find JWT connector (create one if this account was created via Google only)
    connector_result = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    connector = connector_result.scalars().first()

    if not connector:
        connector = UserConnector(
            user_id=user.id,
            provider=Provider.JWT,
            provider_id=user.email
        )
        db.add(connector)

    # Anti-spam: enforce 120s cooldown and max 4 resets/hour per user account
    two_minutes_ago = datetime.now(timezone.utc) - timedelta(seconds=120)
    recent_reset = await db.execute(
        select(SecurityAuditLog)
        .filter(
            SecurityAuditLog.user_email == user.email,
            SecurityAuditLog.event_type == "PASSWORD_RESET_SUCCESS",
            SecurityAuditLog.created_at >= two_minutes_ago
        )
    )
    if recent_reset.scalars().first():
        raise HTTPException(
            status_code=429,
            detail="A password reset was recently requested for this account. Please wait 2 minutes before requesting again."
        )

    one_hour_ago = datetime.now(timezone.utc) - timedelta(hours=1)
    hourly_resets = await db.execute(
        select(func.count(SecurityAuditLog.id))
        .filter(
            SecurityAuditLog.user_email == user.email,
            SecurityAuditLog.event_type == "PASSWORD_RESET_SUCCESS",
            SecurityAuditLog.created_at >= one_hour_ago
        )
    )
    if (hourly_resets.scalar() or 0) >= 4:
        raise HTTPException(
            status_code=429,
            detail="Too many password reset requests for this account. Please try again in an hour."
        )

    # Generate temporary password
    temp_password = _generate_temporary_password(12)
    connector.password_hash = get_password_hash(temp_password)

    # Determine recipient email (prioritize verified recovery email for organization)
    recipient_email = user.organization.verification_email if user.organization else user.email
    account_name = user.organization.org_name if user.organization else (user.full_name or user.email)

    # Audit log
    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="PASSWORD_RESET_SUCCESS",
        ip_address=ip_address,
        user_agent=user_agent
    ))

    await db.commit()

    # Dispatch email
    try:
        await send_password_reset_email(recipient_email, temp_password, account_name)
    except Exception as e:
        logger.error(f"[EMAIL ERROR] Failed to send password reset email to {recipient_email}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to send password reset email. Please try again later."
        )

    return {"message": f"Temporary password sent to {recipient_email}"}


async def change_user_password(user: User, old_password: str, new_password: str, db: AsyncSession, request: Request | None = None) -> dict:
    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    connector_result = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    connector = connector_result.scalars().first()

    if not connector or not connector.password_hash:
        raise HTTPException(
            status_code=400,
            detail="This account does not have a password configured."
        )

    if not verify_password(old_password, connector.password_hash):
        raise HTTPException(
            status_code=400,
            detail="Current password is incorrect."
        )

    connector.password_hash = get_password_hash(new_password)

    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="PASSWORD_CHANGED",
        ip_address=ip_address,
        user_agent=user_agent
    ))

    await db.commit()

    return {"message": "Password changed successfully."}


async def update_organization_profile(
    user: User,
    data: UpdateOrganizationRequest,
    db: AsyncSession,
    request: Request | None = None
) -> User:
    if not user.organization:
        raise HTTPException(
            status_code=400,
            detail="User does not belong to an organization."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    if data.org_name is not None and data.org_name.strip():
        user.organization.org_name = data.org_name.strip()

    if data.personal_name is not None and data.personal_name.strip():
        user.full_name = data.personal_name.strip()

    if data.logo_url is not None and data.logo_url.strip():
        new_logo = data.logo_url.strip()
        old_logo = user.organization.logo_url
        if old_logo and old_logo != new_logo:
            try:
                from app.shared.services.cloudflare_service import delete_file_from_r2
                await delete_file_from_r2(old_logo)
            except Exception as r2_err:
                logger.warning(f"[update_organization_profile] Failed to delete previous logo {old_logo} from R2: {r2_err}")
        user.organization.logo_url = new_logo
        user.pic = new_logo

    if data.website_url is not None:
        user.organization.website_url = data.website_url.strip() if data.website_url.strip() else None

    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="ORG_PROFILE_UPDATED",
        ip_address=ip_address,
        user_agent=user_agent
    ))

    await db.commit()

    result_user = await db.execute(
        select(User).options(selectinload(User.organization)).filter(User.id == user.id)
    )
    updated_user = result_user.scalars().first()
    if not updated_user:
        raise HTTPException(status_code=404, detail="User not found after update")

    return updated_user


async def delete_user_account(
    user: User,
    data: DeleteAccountRequest,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    from app.common.enums import OrgUserRole
    if user.role == OrgUserRole.STUDENT and user.organization_id is not None:
        raise HTTPException(
            status_code=403,
            detail="Student accounts are managed by your organization administrator and cannot be deleted directly."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    # Find connectors
    connector_result = await db.execute(
        select(UserConnector).filter(UserConnector.user_id == user.id)
    )
    connectors = connector_result.scalars().all()

    jwt_connector = next((c for c in connectors if c.provider == Provider.JWT and c.password_hash), None)

    if jwt_connector and jwt_connector.password_hash:
        if not data.password:
            raise HTTPException(status_code=400, detail="Password is required to delete your account.")
        if not verify_password(data.password, jwt_connector.password_hash):
            raise HTTPException(status_code=400, detail="Incorrect password.")
    else:
        expected_text = user.email.lower()
        received_text = (data.confirm_text or "").strip().lower()
        if received_text != expected_text and received_text != "delete":
            raise HTTPException(
                status_code=400,
                detail=f"Please type your email '{user.email}' or 'DELETE' to confirm account deletion."
            )

    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="ACCOUNT_DELETED",
        ip_address=ip_address,
        user_agent=user_agent
    ))

    # GDPR Article 17 (Right to Erasure): Purge uploaded documents, session images, and org logos from Cloudflare R2
    try:
        from app.shared.services.storage_cleanup_service import purge_user_storage_assets
        await purge_user_storage_assets(db, user.id, purge_org_logo=True)
    except Exception as e:
        logger.warning(f"[delete_user_account] Error during storage file erasure: {e}")

    # Clean up associated app reviews to prevent constraint/nullification issues
    try:
        from app.models.app_review import AppReview
        from sqlalchemy import delete as sa_delete
        await db.execute(sa_delete(AppReview).filter(AppReview.user_id == user.id))
    except Exception as e:
        logger.warning(f"[delete_user_account] Error deleting user app reviews: {e}")

    await db.delete(user)
    await db.commit()

    return {"message": "Account successfully deleted."}


async def get_user_providers(user: User, db: AsyncSession) -> dict:
    result = await db.execute(
        select(UserConnector).filter(UserConnector.user_id == user.id)
    )
    connectors = result.scalars().all()

    google_conn = next((c for c in connectors if c.provider == Provider.GOOGLE), None)
    jwt_conn = next((c for c in connectors if c.provider == Provider.JWT), None)

    has_password = bool(jwt_conn and jwt_conn.password_hash)

    providers = [
        {
            "provider": Provider.GOOGLE,
            "is_linked": google_conn is not None,
            "provider_id": google_conn.provider_id if google_conn else None,
            "has_password": False,
        },
        {
            "provider": Provider.JWT,
            "is_linked": has_password,
            "provider_id": user.email if has_password else None,
            "has_password": has_password,
        },
    ]

    active_count = (1 if google_conn else 0) + (1 if has_password else 0)

    return {
        "email": user.email,
        "providers": providers,
        "can_unlink": active_count > 1,
    }


async def unlink_user_provider(
    user: User,
    provider: Provider,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    result = await db.execute(
        select(UserConnector).filter(UserConnector.user_id == user.id)
    )
    connectors = result.scalars().all()

    google_conn = next((c for c in connectors if c.provider == Provider.GOOGLE), None)
    jwt_conn = next((c for c in connectors if c.provider == Provider.JWT and c.password_hash), None)

    active_count = (1 if google_conn else 0) + (1 if jwt_conn else 0)
    if active_count <= 1:
        raise HTTPException(
            status_code=400,
            detail="Cannot disconnect your only authentication method. Please add another login method before disconnecting this one."
        )

    target_conn = next((c for c in connectors if c.provider == provider), None)
    if not target_conn:
        raise HTTPException(
            status_code=404,
            detail=f"Provider '{provider.value}' is not linked to your account."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    await db.delete(target_conn)
    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="PROVIDER_UNLINKED",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    return {"message": f"Successfully disconnected {provider.value} login."}


async def set_user_password(
    user: User,
    new_password: str,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    result = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    connector = result.scalars().first()

    if connector and connector.password_hash:
        raise HTTPException(
            status_code=400,
            detail="A password is already configured for your account. Use change password instead."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    if not connector:
        connector = UserConnector(
            user_id=user.id,
            provider=Provider.JWT,
            provider_id=user.email,
            password_hash=get_password_hash(new_password)
        )
        db.add(connector)
    else:
        connector.password_hash = get_password_hash(new_password)
        connector.provider_id = user.email

    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="PASSWORD_SET",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()
    return {"message": "Password configured successfully."}


async def link_user_google(
    user: User,
    token: str,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    try:
        idinfo = id_token.verify_oauth2_token(
            token, requests.Request(), settings.GOOGLE_CLIENT_ID
        )
    except Exception as e:
        logger.error(f"[GOOGLE LINK ERROR] Invalid token: {e}")
        raise HTTPException(status_code=400, detail="Invalid Google token")

    google_email = idinfo.get("email")
    google_id = idinfo.get("sub")

    if not google_email or not google_id:
        raise HTTPException(status_code=400, detail="Invalid Google token payload")

    # Enforce: Google email must match the user's primary email address
    if google_email.strip().lower() != user.email.strip().lower():
        raise HTTPException(
            status_code=400,
            detail=f"Google email ({google_email}) does not match your Learny Labs account email ({user.email}). To link this Google account, please change your account email first."
        )

    # Check if this google_id is already linked to another user
    result = await db.execute(
        select(UserConnector).filter(
            UserConnector.provider == Provider.GOOGLE,
            UserConnector.provider_id == google_id
        )
    )
    existing_connector = result.scalars().first()
    if existing_connector and existing_connector.user_id != user.id:
        raise HTTPException(
            status_code=400,
            detail="This Google account is already linked to another Learny Labs account."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    if not existing_connector:
        new_connector = UserConnector(
            user_id=user.id,
            provider=Provider.GOOGLE,
            provider_id=google_id
        )
        db.add(new_connector)

    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="GOOGLE_LINKED",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()
    return {"message": "Google account successfully linked."}


async def request_change_email_code(
    user: User,
    new_email: str,
    db: AsyncSession,
    request: Request | None = None,
    relink_ticket: str | None = None
) -> dict:
    from app.models.email_verification import EmailVerification
    from app.shared.services.email_service import send_verification_email

    if relink_ticket:
        verified_sub = verify_relink_ticket(relink_ticket)
        if not verified_sub or verified_sub != str(user.id):
            raise HTTPException(
                status_code=403,
                detail="Verification session expired or invalid. Please verify your current identity again."
            )

    normalized_new_email = new_email.strip().lower()

    # Check if new email is already taken by another user (excluding current user to allow relinking same email)
    user_check = await db.execute(select(User).filter(User.email == normalized_new_email))
    existing_user = user_check.scalars().first()
    if existing_user and existing_user.id != user.id:
        raise HTTPException(status_code=400, detail="This email address is already registered to another account.")

    # Check if new email is already taken by an organization verification email
    org_check = await db.execute(select(Organization).filter(Organization.verification_email == normalized_new_email))
    if org_check.scalars().first():
        raise HTTPException(status_code=400, detail="This email address is already registered to an organization.")

    now = datetime.now(timezone.utc)

    # 180s cooldown
    result = await db.execute(select(EmailVerification).filter(EmailVerification.email == normalized_new_email))
    record = result.scalars().first()
    if record:
        last_sent = record.last_sent_at
        if last_sent and last_sent.tzinfo is None:
            last_sent = last_sent.replace(tzinfo=timezone.utc)
        elapsed = (now - last_sent).total_seconds()
        if elapsed < 180:
            remaining = int(180 - elapsed)
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {remaining} seconds before requesting another verification code."
            )

    # Hourly limits (max 5 per hour for this email)
    one_hour_ago = now - timedelta(hours=1)
    audit_res = await db.execute(
        select(func.count(SecurityAuditLog.id)).filter(
            SecurityAuditLog.user_email == normalized_new_email,
            SecurityAuditLog.event_type == "VERIFICATION_CODE_SENT",
            SecurityAuditLog.created_at >= one_hour_ago
        )
    )
    if (audit_res.scalar() or 0) >= 5:
        raise HTTPException(
            status_code=429,
            detail="Too many verification code requests for this email. Please try again in an hour."
        )

    import secrets
    code = f"{secrets.randbelow(900000) + 100000}"
    expires_at = now + timedelta(minutes=10)

    if record:
        record.code = code
        record.expires_at = expires_at
        record.last_sent_at = now
        record.is_verified = False
    else:
        record = EmailVerification(
            email=normalized_new_email,
            code=code,
            expires_at=expires_at,
            last_sent_at=now,
            is_verified=False
        )
        db.add(record)

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None
    db.add(SecurityAuditLog(
        user_email=normalized_new_email,
        event_type="VERIFICATION_CODE_SENT",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    await send_verification_email(normalized_new_email, code)
    return {"message": f"Verification code sent to {normalized_new_email}"}


async def verify_and_change_email(
    user: User,
    new_email: str,
    code: str,
    db: AsyncSession,
    request: Request | None = None,
    relink_ticket: str | None = None,
    new_password: str | None = None
) -> dict:
    from app.shared.services.verification_service import verify_email_code

    if relink_ticket:
        verified_sub = verify_relink_ticket(relink_ticket)
        if not verified_sub or verified_sub != str(user.id):
            raise HTTPException(
                status_code=403,
                detail="Verification session expired or invalid. Please verify your current identity again."
            )

    normalized_new_email = new_email.strip().lower()
    old_email = user.email

    # Re-verify collisions (excluding current user to allow relinking same email)
    user_check = await db.execute(select(User).filter(User.email == normalized_new_email))
    existing_user = user_check.scalars().first()
    if existing_user and existing_user.id != user.id:
        raise HTTPException(status_code=400, detail="This email address is already registered to another account.")

    org_check = await db.execute(select(Organization).filter(Organization.verification_email == normalized_new_email))
    if org_check.scalars().first():
        raise HTTPException(status_code=400, detail="This email address is already registered to an organization.")

    # Verify code
    await verify_email_code(normalized_new_email, code, db)

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    # Update user email
    user.email = normalized_new_email

    # Find or create JWT connector
    jwt_res = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    jwt_connector = jwt_res.scalars().first()
    if jwt_connector:
        jwt_connector.provider_id = normalized_new_email
    else:
        jwt_connector = UserConnector(
            user_id=user.id,
            provider=Provider.JWT,
            provider_id=normalized_new_email,
            password_hash=None
        )
        db.add(jwt_connector)

    if new_password:
        jwt_connector.password_hash = get_password_hash(new_password)

    # If transitioning to JWT or changing email, ensure user has a valid password
    if not jwt_connector.password_hash:
        raise HTTPException(
            status_code=400,
            detail="A password meeting security requirements is required when switching to email login."
        )

    # If user had a Google connector and password is set, unlink previous Google account since they relinked to JWT
    google_res = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.GOOGLE
        )
    )
    google_connector = google_res.scalars().first()
    google_unlinked = False
    if google_connector and jwt_connector.password_hash:
        await db.delete(google_connector)
        google_unlinked = True

    db.add(SecurityAuditLog(
        user_email=normalized_new_email,
        event_type="EMAIL_CHANGED",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    msg = f"Email successfully updated to {normalized_new_email}."
    if google_unlinked:
        msg += " Your previous Google connection was disconnected to match your new email. You can re-link Google anytime."

    return {"message": msg, "email": normalized_new_email}


async def change_email_via_google(
    user: User,
    token: str,
    db: AsyncSession,
    request: Request | None = None,
    relink_ticket: str | None = None
) -> dict:
    from app.models.organization import Organization

    if relink_ticket:
        verified_sub = verify_relink_ticket(relink_ticket)
        if not verified_sub or verified_sub != str(user.id):
            raise HTTPException(
                status_code=403,
                detail="Verification session expired or invalid. Please verify your current identity again."
            )

    try:
        idinfo = id_token.verify_oauth2_token(
            token, requests.Request(), settings.GOOGLE_CLIENT_ID
        )
    except Exception as e:
        logger.error(f"[GOOGLE CHANGE EMAIL ERROR] Invalid token: {e}")
        raise HTTPException(status_code=400, detail="Invalid Google authentication token.")

    new_google_email = idinfo.get("email")
    new_google_id = idinfo.get("sub")

    if not new_google_email or not new_google_id:
        raise HTTPException(status_code=400, detail="Invalid Google token payload.")

    normalized_new_email = new_google_email.strip().lower()
    old_email = user.email.strip().lower()

    # Check if this exact Google account is already linked to this user
    user_google_res = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.GOOGLE
        )
    )
    user_google_conn = user_google_res.scalars().first()

    if normalized_new_email == old_email and user_google_conn and user_google_conn.provider_id == new_google_id:
        return {
            "message": "Google identity re-authenticated successfully. Your account is already linked to this Google email.",
            "email": user.email,
            "reauthenticated": True
        }

    # Check if the new email is already taken by another user
    existing_user_result = await db.execute(select(User).filter(User.email == normalized_new_email))
    existing_user = existing_user_result.scalars().first()
    if existing_user and existing_user.id != user.id:
        raise HTTPException(
            status_code=400,
            detail=f"The Google account ({normalized_new_email}) is already registered to another Learny Labs user."
        )

    # Check if new email belongs to an organization verification email
    org_check = await db.execute(select(Organization).filter(Organization.verification_email == normalized_new_email))
    if org_check.scalars().first():
        raise HTTPException(
            status_code=400,
            detail="This email address is already registered to an organization."
        )

    # Check if google_id is linked to another user
    conn_result = await db.execute(
        select(UserConnector).filter(
            UserConnector.provider == Provider.GOOGLE,
            UserConnector.provider_id == new_google_id
        )
    )
    existing_conn = conn_result.scalars().first()
    if existing_conn and existing_conn.user_id != user.id:
        raise HTTPException(
            status_code=400,
            detail="This Google account is already linked to another Learny Labs account."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    # Update user.email
    user.email = normalized_new_email

    # Update or create Google connector
    user_google_res = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.GOOGLE
        )
    )
    user_google_conn = user_google_res.scalars().first()
    if user_google_conn:
        user_google_conn.provider_id = new_google_id
    else:
        new_conn = UserConnector(
            user_id=user.id,
            provider=Provider.GOOGLE,
            provider_id=new_google_id
        )
        db.add(new_conn)

    # If user has JWT connector, update its provider_id to new email
    jwt_res = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    jwt_connector = jwt_res.scalars().first()
    if jwt_connector:
        jwt_connector.provider_id = normalized_new_email

    db.add(SecurityAuditLog(
        user_email=normalized_new_email,
        event_type="EMAIL_CHANGED_VIA_GOOGLE",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    return {
        "message": f"Successfully updated your account email and Google link to {normalized_new_email}.",
        "email": normalized_new_email,
        "reauthenticated": False
    }


async def verify_current_google_identity(
    user: User,
    token: str,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    try:
        idinfo = id_token.verify_oauth2_token(
            token, requests.Request(), settings.GOOGLE_CLIENT_ID
        )
    except Exception as e:
        logger.error(f"[VERIFY CURRENT GOOGLE ERROR] Invalid token: {e}")
        raise HTTPException(status_code=400, detail="Invalid Google authentication token.")

    google_email = idinfo.get("email")
    google_id = idinfo.get("sub")

    if not google_email or not google_id:
        raise HTTPException(status_code=400, detail="Invalid Google token payload.")

    normalized_google_email = google_email.strip().lower()
    normalized_current_email = user.email.strip().lower()

    if normalized_google_email != normalized_current_email:
        raise HTTPException(
            status_code=400,
            detail=f"The Google account used ({normalized_google_email}) does not match your currently linked account ({normalized_current_email}). Please authenticate with your current account first."
        )

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    db.add(SecurityAuditLog(
        user_email=user.email,
        event_type="CURRENT_IDENTITY_VERIFIED_GOOGLE",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    ticket = create_relink_ticket(str(user.id))
    return {
        "verified": True,
        "relink_ticket": ticket,
        "message": "Current Google identity verified successfully. You may now choose what to relink."
    }


async def request_current_email_verification_code(
    user: User,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    from app.models.email_verification import EmailVerification
    from app.shared.services.email_service import send_verification_email

    normalized_email = user.email.strip().lower()
    now = datetime.now(timezone.utc)

    # 60s cooldown for current email verification
    result = await db.execute(select(EmailVerification).filter(EmailVerification.email == normalized_email))
    record = result.scalars().first()
    if record:
        last_sent = record.last_sent_at
        if last_sent and last_sent.tzinfo is None:
            last_sent = last_sent.replace(tzinfo=timezone.utc)
        elapsed = (now - last_sent).total_seconds()
        if elapsed < 60:
            remaining = int(60 - elapsed)
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {remaining} seconds before requesting another code."
            )

    import secrets
    code = f"{secrets.randbelow(900000) + 100000}"
    expires_at = now + timedelta(minutes=10)

    if record:
        record.code = code
        record.expires_at = expires_at
        record.last_sent_at = now
        record.is_verified = False
    else:
        record = EmailVerification(
            email=normalized_email,
            code=code,
            expires_at=expires_at,
            last_sent_at=now,
            is_verified=False
        )
        db.add(record)

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None
    db.add(SecurityAuditLog(
        user_email=normalized_email,
        event_type="CURRENT_VERIFICATION_CODE_SENT",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    await send_verification_email(normalized_email, code)
    return {"message": f"Verification code sent to {normalized_email}"}


async def verify_current_email_code(
    user: User,
    code: str,
    db: AsyncSession,
    request: Request | None = None
) -> dict:
    from app.shared.services.verification_service import verify_email_code

    normalized_email = user.email.strip().lower()
    is_valid = await verify_email_code(normalized_email, code, db)
    if not is_valid:
        raise HTTPException(status_code=400, detail="Invalid or expired verification code.")

    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    db.add(SecurityAuditLog(
        user_email=normalized_email,
        event_type="CURRENT_IDENTITY_VERIFIED_CODE",
        ip_address=ip_address,
        user_agent=user_agent
    ))
    await db.commit()

    ticket = create_relink_ticket(str(user.id))
    return {
        "verified": True,
        "relink_ticket": ticket,
        "message": "Current email identity verified successfully. You may now choose what to relink."
    }






