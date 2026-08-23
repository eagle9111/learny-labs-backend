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
from app.common.enums import Provider
import bcrypt
from app.models.organization import Organization
from app.models.security_audit import SecurityAuditLog
from app.schemas.auth_schema import (
    OrgRegistrationRequest,
    UpdateOrganizationRequest,
    DeleteAccountRequest,
)

settings = get_settings()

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

        # Generate JWT tokens
        access_token = create_access_token(subject=str(user.id))
        refresh_token = create_refresh_token(subject=str(user.id))

        return user, access_token, refresh_token

    except ValueError as e:
        print(f"[AUTH ERROR] Google token verification failed: {e}")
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
        select(User).options(selectinload(User.organization)).filter(User.email == email)
    )
    user = result.scalars().first()
    if not user:
        await log_audit("LOGIN_FAILED")
        raise HTTPException(status_code=401, detail="Invalid email or password")
    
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
    # Verify the email verification code before inserting any data
    from app.shared.services.verification_service import verify_email_code
    await verify_email_code(data.verification_email, data.verification_code, db)

    # Check if user email exists
    full_email = f"{data.org_email_slug}@learny-labs.com"
    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None

    result = await db.execute(select(User).filter(User.email == full_email))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="Organization email already exists")

    # Check if slug exists in orgs
    result = await db.execute(select(Organization).filter(Organization.org_email_slug == data.org_email_slug))
    if result.scalars().first():
        raise HTTPException(status_code=400, detail="Organization slug already taken")

    # Create User
    user = User(
        email=full_email,
        full_name=data.personal_name,
        pic=data.logo_url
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

    # Create Organization with verified status
    org = Organization(
        user_id=user.id,
        org_name=data.org_name,
        org_email_slug=data.org_email_slug,
        verification_email=data.verification_email,
        logo_url=data.logo_url,
        website_url=data.website_url,
        is_verified=True
    )
    db.add(org)
    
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

    access_token = create_access_token(subject=str(user.id))
    refresh_token = create_refresh_token(subject=str(user.id))
    
    return user, access_token, refresh_token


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
        print(f"[EMAIL ERROR] Failed to send password reset email to {recipient_email}: {e}")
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



