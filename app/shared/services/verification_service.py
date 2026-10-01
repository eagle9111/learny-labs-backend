import logging
import secrets
from datetime import datetime, timedelta, timezone
from fastapi import HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.email_verification import EmailVerification
from app.shared.services.email_service import send_verification_email

logger = logging.getLogger(__name__)

RESEND_COOLDOWN_SECONDS = 180  # 3 minutes cooldown
CODE_EXPIRATION_MINUTES = 10   # 10 minutes validity

async def send_verification_code(email: str, db: AsyncSession, request: Request | None = None) -> dict:
    from sqlalchemy import func
    from app.models.security_audit import SecurityAuditLog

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

    # 1. Enforce 3-minute cooldown per email address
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

    # 2. Enforce spam limits: max 5 requests per hour, max 12 requests per 24 hours per target email
    one_hour_ago = now - timedelta(hours=1)
    audit_hourly_res = await db.execute(
        select(func.count(SecurityAuditLog.id)).filter(
            SecurityAuditLog.user_email == normalized_email,
            SecurityAuditLog.event_type == "VERIFICATION_CODE_SENT",
            SecurityAuditLog.created_at >= one_hour_ago
        )
    )
    if (audit_hourly_res.scalar() or 0) >= 5:
        raise HTTPException(
            status_code=429,
            detail="Too many verification code requests for this email. Please try again in an hour."
        )

    twenty_four_hours_ago = now - timedelta(hours=24)
    audit_daily_res = await db.execute(
        select(func.count(SecurityAuditLog.id)).filter(
            SecurityAuditLog.user_email == normalized_email,
            SecurityAuditLog.event_type == "VERIFICATION_CODE_SENT",
            SecurityAuditLog.created_at >= twenty_four_hours_ago
        )
    )
    if (audit_daily_res.scalar() or 0) >= 12:
        raise HTTPException(
            status_code=429,
            detail="Daily verification limit reached for this email address. Please try again tomorrow."
        )

    # Generate a cryptographically secure 6-digit numeric code
    code = f"{secrets.randbelow(1000000):06d}"
    expires_at = now + timedelta(minutes=CODE_EXPIRATION_MINUTES)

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

    # Log security audit record for anti-spam tracking
    ip_address = request.client.host if request and request.client else None
    user_agent = request.headers.get("user-agent") if request else None
    db.add(SecurityAuditLog(
        user_email=normalized_email,
        event_type="VERIFICATION_CODE_SENT",
        ip_address=ip_address,
        user_agent=user_agent
    ))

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
        "expires_in_minutes": CODE_EXPIRATION_MINUTES,
        "expires_in_days": 0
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
