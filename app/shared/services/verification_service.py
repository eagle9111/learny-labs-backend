import logging
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.email_verification import EmailVerification
from app.shared.services.email_service import send_verification_email

logger = logging.getLogger(__name__)

RESEND_COOLDOWN_SECONDS = 180  # 3 minutes cooldown
CODE_EXPIRATION_DAYS = 5       # 5 days validity

async def send_verification_code(email: str, db: AsyncSession) -> dict:
    normalized_email = email.strip().lower()
    now = datetime.now(timezone.utc)

    # Check if verification email is already registered to an existing organization or user
    from app.models.organization import Organization
    from app.models.user import User

    org_res = await db.execute(select(Organization).filter(Organization.verification_email == normalized_email))
    if org_res.scalars().first():
        raise HTTPException(
            status_code=400,
            detail="This email address is already registered to an existing organization."
        )

    user_res = await db.execute(select(User).filter(User.email == normalized_email))
    if user_res.scalars().first():
        raise HTTPException(
            status_code=400,
            detail="This email address is already registered to an existing user account."
        )

    # Check for existing record to enforce 3-minute cooldown
    result = await db.execute(select(EmailVerification).filter(EmailVerification.email == normalized_email))
    record = result.scalars().first()

    if record:
        elapsed = (now - record.last_sent_at).total_seconds()
        if elapsed < RESEND_COOLDOWN_SECONDS:
            remaining = int(RESEND_COOLDOWN_SECONDS - elapsed)
            raise HTTPException(
                status_code=429,
                detail=f"Please wait {remaining} seconds before requesting another code."
            )

    # Generate a cryptographically secure 6-digit numeric code
    code = f"{secrets.randbelow(1000000):06d}"
    expires_at = now + timedelta(days=CODE_EXPIRATION_DAYS)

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

    await db.commit()

    # Dispatch email via Zoho SMTP
    try:
        await send_verification_email(normalized_email, code)
    except Exception as e:
        logger.error(f"[EMAIL ERROR] Failed to send verification email to {normalized_email}: {e}")
        raise HTTPException(
            status_code=500,
            detail="Failed to send verification email. Please check the email address or try again later."
        )

    return {
        "message": f"Verification code sent to {normalized_email}",
        "cooldown_seconds": RESEND_COOLDOWN_SECONDS,
        "expires_in_days": CODE_EXPIRATION_DAYS
    }


async def verify_email_code(email: str, code: str, db: AsyncSession) -> bool:
    normalized_email = email.strip().lower()
    cleaned_code = code.strip()

    result = await db.execute(select(EmailVerification).filter(EmailVerification.email == normalized_email))
    record = result.scalars().first()

    if not record or record.code != cleaned_code:
        raise HTTPException(status_code=400, detail="Invalid verification code")

    now = datetime.now(timezone.utc)
    if now > record.expires_at:
        raise HTTPException(status_code=400, detail="Verification code has expired. Please request a new code.")

    # Mark as verified
    record.is_verified = True
    await db.commit()

    return True
