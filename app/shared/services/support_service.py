import logging
import re
import time
import hashlib
from collections import defaultdict
from typing import Optional
from fastapi import UploadFile, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.models.user import User
from app.models.organization import Organization
from app.common.enums import NotificationType, HelpReportCategory
from app.core.file_validation import validate_support_attachment
from app.shared.services.notification_service import create_notification
from app.shared.services.email_service import send_support_inquiry_email
from app.shared.services.cloudflare_service import upload_file_to_r2

logger = logging.getLogger(__name__)

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

# Common temporary disposable email domains blocked from spamming
DISPOSABLE_DOMAINS = {
    "mailinator.com", "tempmail.com", "10minutemail.com", "guerrillamail.com",
    "sharklasers.com", "trashmail.com", "dispostable.com", "yopmail.com",
    "getairmail.com", "fakemailgenerator.com", "throwawaymail.com",
    "mytemp.email", "temp-mail.org", "nada.ltd", "burnermail.io",
    "emailondeck.com", "guerrillamailblock.com", "guerrillamail.net"
}

# In-memory sliding window history: email -> list of submission epoch timestamps
_EMAIL_SUBMISSION_HISTORY: dict[str, list[float]] = defaultdict(list)
# In-memory duplicate content tracker: content_hash -> epoch timestamp
_RECENT_CONTENT_HASHES: dict[str, float] = {}


def check_support_rate_limits(clean_email: str, clean_subject: str, clean_message: str) -> None:
    """
    Multi-tier rate limiting and anti-abuse checks per email:
    1. Blocks temporary disposable email providers.
    2. Rejects exact duplicate submissions within 10 minutes.
    3. Minimum 20-second cooldown between consecutive inquiries from the same email.
    4. Burst limit: maximum 3 inquiries per 10 minutes per email.
    5. Daily quota: maximum 8 inquiries per 24 hours per email.
    """
    now = time.time()

    # 1. Block disposable domains
    domain = clean_email.split("@")[-1].lower() if "@" in clean_email else ""
    if domain in DISPOSABLE_DOMAINS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Temporary or disposable email domains are not permitted. Please provide a valid personal or organizational email address.",
        )

    # 2. Prevent duplicate message spam
    content_hash = hashlib.sha256(f"{clean_email}:{clean_subject.lower()}:{clean_message.lower()}".encode()).hexdigest()
    last_identical = _RECENT_CONTENT_HASHES.get(content_hash)
    if last_identical and (now - last_identical < 600):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have already submitted an identical message recently. Please allow our team time to review your inquiry.",
        )

    # 3. Clean up history older than 24h
    cutoff_24h = now - 86400
    cutoff_10m = now - 600

    history = [t for t in _EMAIL_SUBMISSION_HISTORY[clean_email] if t > cutoff_24h]
    _EMAIL_SUBMISSION_HISTORY[clean_email] = history

    # Check cooldown (20 seconds between consecutive sends)
    if history and (now - history[-1] < 20):
        wait_seconds = int(20 - (now - history[-1]))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {max(1, wait_seconds)} seconds before sending another message.",
        )

    # Check 10-minute burst limit (max 3)
    recent_10m = [t for t in history if t > cutoff_10m]
    if len(recent_10m) >= 3:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have sent multiple inquiries recently. Please wait 10 minutes before submitting again.",
        )

    # Check 24-hour limit (max 8)
    if len(history) >= 8:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily inquiry limit reached for this email address. Please try again tomorrow or contact us directly.",
        )


def record_successful_submission(clean_email: str, clean_subject: str, clean_message: str) -> None:
    """
    Records a successful submission in memory for rate limiting.
    """
    now = time.time()
    _EMAIL_SUBMISSION_HISTORY[clean_email].append(now)
    content_hash = hashlib.sha256(f"{clean_email}:{clean_subject.lower()}:{clean_message.lower()}".encode()).hexdigest()
    _RECENT_CONTENT_HASHES[content_hash] = now


def validate_email_address(email: str) -> str:
    """
    Validates and normalizes an email address.
    """
    cleaned = (email or "").strip().lower()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Email address is required.",
        )
    if len(cleaned) > 254 or not EMAIL_REGEX.match(cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a valid email address.",
        )
    return cleaned


def validate_report_text(subject: str, message: str) -> tuple[str, str]:
    """
    Validates the subject and message content.
    """
    clean_subj = (subject or "").strip()
    clean_msg = (message or "").strip()

    if not clean_subj:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Subject is required.",
        )
    if len(clean_subj) > 200:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Subject cannot exceed 200 characters.",
        )

    if not clean_msg:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message content is required.",
        )
    if len(clean_msg) < 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message content must be at least 10 characters long.",
        )
    if len(clean_msg) > 10000:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Message content cannot exceed 10,000 characters.",
        )

    return clean_subj, clean_msg


async def resolve_sender_entities(
    db: AsyncSession, email: str
) -> tuple[Optional[User], Optional[Organization]]:
    """
    Safely resolves existing user or organization by email using parameterized SQLAlchemy queries
    to prevent any SQL injection risks.
    """
    user_stmt = select(User).filter(User.email == email)
    user_res = await db.execute(user_stmt)
    user_obj = user_res.scalars().first()

    org_obj: Optional[Organization] = None
    if user_obj and user_obj.organization_id:
        org_stmt = select(Organization).filter(Organization.id == user_obj.organization_id)
        org_res = await db.execute(org_stmt)
        org_obj = org_res.scalars().first()
    else:
        org_stmt = select(Organization).filter(Organization.verification_email == email)
        org_res = await db.execute(org_stmt)
        org_obj = org_res.scalars().first()

    return user_obj, org_obj


async def submit_help_report(
    db: AsyncSession,
    email: str,
    subject: str,
    message: str,
    category: HelpReportCategory = HelpReportCategory.GENERAL_INQUIRY,
    attachment: Optional[UploadFile] = None,
    honeypot: Optional[str] = None,
) -> dict:
    """
    Processes and submits a help/report inquiry:
    1. Checks silent honeypot field (drops automated bots immediately).
    2. Validates email, subject, message, and category.
    3. Enforces multi-tier anti-spam limits (burst, cooldown, daily, and disposable checks).
    4. Enforces enterprise security on attachments (<= 5MB, safe extensions, magic bytes).
    5. Uploads attachment to Cloudflare R2 if available.
    6. Associates with existing User / Org via parameterized query.
    7. Saves notification in database for admin inbox.
    8. Sends email to SUPPORT_EMAIL with the attachment.
    """
    # 1. Bot honeypot check (hidden field in frontend, bots fill it, humans don't)
    if honeypot and honeypot.strip():
        logger.warning(f"[SupportService] Automated spam bot detected via honeypot: {email}")
        return {
            "status": "success",
            "message": "Your inquiry has been submitted successfully. Our team will get back to you shortly.",
            "category": category.value,
        }

    clean_email = validate_email_address(email)
    clean_subject, clean_message = validate_report_text(subject, message)

    # 2. Multi-tier anti-abuse & rate limit checks
    check_support_rate_limits(clean_email, clean_subject, clean_message)

    file_bytes: Optional[bytes] = None
    file_name: Optional[str] = None
    content_type: Optional[str] = None
    attachment_url: Optional[str] = None
    file_size = 0

    if attachment and attachment.filename:
        # Determine file size
        if attachment.size:
            file_size = attachment.size
        else:
            attachment.file.seek(0, 2)
            file_size = attachment.file.tell()
            attachment.file.seek(0)

        file_bytes = await attachment.read()
        await attachment.seek(0)

        file_name = attachment.filename
        content_type = attachment.content_type or "application/octet-stream"

        # Validate attachment (size <= 5MB, extension security, mime check, magic bytes)
        validate_support_attachment(
            filename=file_name,
            content_type=content_type,
            file_size=file_size,
            file_bytes=file_bytes,
        )

        # Attempt safe upload to Cloudflare R2
        try:
            r2_res = await upload_file_to_r2(attachment, folder_name="support_reports", prefix="support")
            attachment_url = r2_res.get("secure_url")
            file_name = r2_res.get("filename", file_name)
        except Exception as r2_err:
            logger.warning(f"[SupportService] Cloudflare R2 upload skipped or failed: {r2_err}")

    # Safely lookup user or organization
    user_obj, org_obj = await resolve_sender_entities(db, clean_email)
    sender_user_id = user_obj.id if user_obj else None
    org_id = org_obj.id if org_obj else (user_obj.organization_id if user_obj else None)

    # 3. Create notification in database
    notification_data = {
        "sender_email": clean_email,
        "subject": clean_subject,
        "category": category.value,
        "from_user_email": clean_email,
        "attachment_name": file_name,
        "attachment_size": file_size if file_bytes else None,
        "attachment_url": attachment_url,
    }

    category_label = category.value.replace("_", " ").title()
    await create_notification(
        db=db,
        type=NotificationType.SUPPORT_INQUIRY,
        title=f"[{category_label}] {clean_subject}",
        message=clean_message,
        data=notification_data,
        sender_user_id=sender_user_id,
        organization_id=org_id,
    )

    # 4. Dispatch email to centralized support email
    try:
        await send_support_inquiry_email(
            from_user_email=clean_email,
            inquiry_subject=clean_subject,
            message=clean_message,
            category=category.value,
            attachment_bytes=file_bytes,
            attachment_filename=file_name,
            attachment_content_type=content_type,
            attachment_url=attachment_url,
        )
    except Exception as email_err:
        logger.warning(f"[SupportService] Failed to dispatch support inquiry email: {email_err}")

    # 5. Record successful submission for email rate limiting
    record_successful_submission(clean_email, clean_subject, clean_message)

    return {
        "status": "success",
        "message": "Your inquiry has been submitted successfully. Our team will get back to you shortly.",
        "category": category.value,
    }
