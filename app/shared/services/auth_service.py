import logging
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from fastapi import HTTPException, Request
from google.oauth2 import id_token
from google.auth.transport import requests
from app.core.config import get_settings
from app.security.jwt_handler import create_access_token, create_refresh_token, verify_token
from app.models.user import User
from app.models.user_connector import UserConnector
from app.common.enums import Provider, OrgUserRole
import bcrypt
from app.models.organization import Organization
from app.models.security_audit import SecurityAuditLog
from app.schemas.auth_schema import (
    OrgRegistrationRequest,
    UpdateOrganizationRequest,
    DeleteAccountRequest,
)

logger = logging.getLogger(__name__)
settings = get_settings()

async def check_global_user_limit(db: AsyncSession) -> None:
    """
    Ensures the total count of registered users across all roles (personal, org owners, students)
    does not exceed the configured MAX_GLOBAL_USERS limit.
    """
    if getattr(settings, "MAX_GLOBAL_USERS", 0) <= 0:
        return

    count_result = await db.execute(select(func.count(User.id)))
    current_count = count_result.scalar() or 0
    if current_count >= settings.MAX_GLOBAL_USERS:
        raise HTTPException(
            status_code=403,
            detail=f"We have reached our early access capacity for this launch phase ({settings.MAX_GLOBAL_USERS:,} users)! We are scaling infrastructure quickly — contact our team to request priority access or join the upcoming wave."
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

    await log_audit("LOGIN_SUCCESS")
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


async def reset_organization_password(email: str, db: AsyncSession, request: Request | None = None) -> dict:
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

    # Find JWT connector
    connector_result = await db.execute(
        select(UserConnector).filter(
            UserConnector.user_id == user.id,
            UserConnector.provider == Provider.JWT
        )
    )
    connector = connector_result.scalars().first()

    if not connector:
        raise HTTPException(
            status_code=400,
            detail="This account does not use password authentication."
        )

    # Generate temporary password
    temp_password = _generate_temporary_password(12)
    connector.password_hash = get_password_hash(temp_password)

    # Determine recipient email (prioritize verified recovery email for organization)
    recipient_email = user.organization.verification_email if user.organization else user.email
    org_name = user.organization.org_name if user.organization else user.full_name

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
        await send_password_reset_email(recipient_email, temp_password, org_name)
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
        user.organization.logo_url = data.logo_url.strip()
        user.pic = data.logo_url.strip()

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

    await db.delete(user)
    await db.commit()

    return {"message": "Account successfully deleted."}



