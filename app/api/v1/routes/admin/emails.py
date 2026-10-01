import logging
import asyncio
from typing import List
from fastapi import APIRouter, Depends, HTTPException, status, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select

from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.models.security_audit import SecurityAuditLog
from app.schemas.admin_email_schema import (
    AdminSendEmailRequest,
    AdminSendEmailResponse,
    AdminEmailPreviewResponse,
)
from app.shared.services.email_service import (
    send_admin_professional_email,
    build_admin_professional_email_html,
)

logger = logging.getLogger(__name__)

router = APIRouter()


def replace_name_placeholders(text: str | None, full_name: str | None) -> str | None:
    """
    Replaces common template placeholders ([Student Name], {name}, etc.)
    with the actual full name of the student fetched from the database,
    or a graceful fallback ('there') if the name is not registered.
    """
    if not text:
        return text
    clean_name = (full_name or "").strip()
    rep = clean_name if clean_name else "there"
    
    placeholders = [
        "[Student Name]",
        "[student name]",
        "[StudentName]",
        "[student_name]",
        "{student_name}",
        "{name}",
        "[User Name]",
        "[user name]",
        "[Name]",
        "[name]",
    ]
    res = text
    for ph in placeholders:
        if ph in res:
            res = res.replace(ph, rep)
    return res


async def _dispatch_emails_background_worker(
    target_emails: List[str],
    user_name_map: dict,
    payload_dict: dict,
    admin_email: str,
):
    """
    Background worker that dispatches professional emails with concurrency control
    and delay so SMTP limits are not exceeded and the event loop is never blocked.
    Replaces [Student Name] tags with the individual student's real name from DB.
    """
    semaphore = asyncio.Semaphore(2)  # up to 2 concurrent SMTP dispatches
    delivered = 0
    failed = []

    async def _send_one(to_addr: str):
        nonlocal delivered
        async with semaphore:
            try:
                # Personalize per student using real name from DB
                student_name = user_name_map.get(to_addr.strip().lower())
                p_subject = replace_name_placeholders(payload_dict["subject"], student_name)
                p_body = replace_name_placeholders(payload_dict["body"], student_name)
                p_headline = replace_name_placeholders(payload_dict.get("headline"), student_name)
                if payload_dict.get("greeting") and payload_dict["greeting"].strip():
                    p_greeting = replace_name_placeholders(payload_dict["greeting"], student_name)
                else:
                    p_greeting = f"Hi {student_name}," if student_name else "Hi there,"
                p_sign_off = replace_name_placeholders(payload_dict.get("sign_off"), student_name)

                await send_admin_professional_email(
                    to_email=to_addr,
                    subject=p_subject or payload_dict["subject"],
                    body=p_body or payload_dict["body"],
                    headline=p_headline,
                    greeting=p_greeting,
                    badge_text=payload_dict.get("badge_text"),
                    badge_type=payload_dict.get("badge_type"),
                    cta_text=payload_dict.get("cta_text"),
                    cta_url=payload_dict.get("cta_url"),
                    sign_off=p_sign_off,
                    sender_name=payload_dict.get("sender_name") or "Learny Labs",
                    sender_address=payload_dict.get("sender_address") or "noreply@learny-labs.com",
                    include_unsubscribe=payload_dict.get("include_unsubscribe", True),
                )
                delivered += 1
                await asyncio.sleep(0.2)  # Gentle delay between SMTP dispatches
            except Exception as e:
                logger.error(f"[AdminEmail] Background dispatch failed for {to_addr}: {e}")
                failed.append(to_addr)

    tasks = [_send_one(email) for email in target_emails]
    await asyncio.gather(*tasks, return_exceptions=True)
    logger.info(
        f"[AdminEmail] Finished background broadcast initiated by {admin_email}. "
        f"Delivered: {delivered}/{len(target_emails)}. Failed: {len(failed)}"
    )


@router.get(
    "/lookup-user",
    summary="Look up student details by email for live personalization",
)
async def lookup_user_by_email(
    email: str,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Fetches the registered student's full name by email from the database
    so the admin console can auto-personalize greetings and messages.
    """
    clean = email.strip().lower()
    res = await db.execute(select(User).filter(User.email.ilike(clean)))
    found = res.scalars().first()
    if not found:
        return {"found": False, "email": clean, "full_name": None}
    return {
        "found": True,
        "email": found.email,
        "full_name": found.full_name or "Learner",
        "role": found.role.value if hasattr(found.role, "value") else str(found.role),
    }


@router.post(
    "/preview",
    response_model=AdminEmailPreviewResponse,
    summary="Preview professional email HTML before sending",
)
async def preview_admin_email(
    payload: AdminSendEmailRequest,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Renders the exact responsive HTML template for live previewing in the admin console.
    If a specific recipient email is provided, resolves their real name from the database.
    """
    student_name = None
    if "@" in payload.recipient_email:
        clean_rec = payload.recipient_email.strip().lower()
        res = await db.execute(select(User.full_name).filter(User.email.ilike(clean_rec)))
        db_name = res.scalars().first()
        if db_name:
            student_name = db_name.strip()

    p_subject = replace_name_placeholders(payload.subject, student_name)
    p_body = replace_name_placeholders(payload.body, student_name)
    p_headline = replace_name_placeholders(payload.headline, student_name)
    if payload.greeting and payload.greeting.strip():
        p_greeting = replace_name_placeholders(payload.greeting, student_name)
    else:
        p_greeting = (
            f"Hi {student_name},"
            if student_name
            else ("Hi [Student Name]," if payload.recipient_email == "all" else "Hi there,")
        )
    p_sign_off = replace_name_placeholders(payload.sign_off, student_name)

    html = build_admin_professional_email_html(
        subject=p_subject or payload.subject,
        body=p_body or payload.body,
        headline=p_headline,
        greeting=p_greeting,
        badge_text=payload.badge_text,
        badge_type=payload.badge_type.value if hasattr(payload.badge_type, "value") else str(payload.badge_type or "announcement"),
        cta_text=payload.cta_text,
        cta_url=payload.cta_url,
        sign_off=p_sign_off,
        sender_address=payload.sender_address or "noreply@learny-labs.com",
        include_unsubscribe=True if payload.include_unsubscribe is not False else False,
        recipient_email=payload.recipient_email if "@" in payload.recipient_email else None,
    )
    return {"html": html}


@router.post(
    "/send",
    response_model=AdminSendEmailResponse,
    summary="Dispatch professional administrative email to recipient(s)",
)
async def send_admin_email(
    payload: AdminSendEmailRequest,
    background_tasks: BackgroundTasks,
    admin_user: User = Depends(get_current_admin_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Dispatches a professional administrative email to specified recipient(s).
    Supports single email, comma-separated list, or broadcast segments ('all').
    Fetches real student names from the database to personalize greetings automatically.
    Dispatches asynchronously via background queue for instant responsiveness.
    """
    recipient_raw = payload.recipient_email.strip()
    target_emails: List[str] = []
    is_broadcast = recipient_raw.lower() in ("all", "all_users")

    if is_broadcast:
        # Fetch all active user emails
        res = await db.execute(select(User.email).filter(User.is_active == True))
        all_emails = [e.strip() for e in res.scalars().all() if e and "@" in e]

        # Exclude unsubscribed users
        unsub_res = await db.execute(
            select(SecurityAuditLog.user_email).filter(SecurityAuditLog.event_type == "EMAIL_UNSUBSCRIBED")
        )
        unsub_emails = set(e.strip().lower() for e in unsub_res.scalars().all() if e)

        target_emails = [e for e in all_emails if e.lower() not in unsub_emails]
        if not target_emails:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="No eligible active users found to broadcast to (all users may have unsubscribed).",
            )
    else:
        # Split comma-separated emails or single email
        parts = [p.strip() for p in recipient_raw.split(",") if p.strip()]
        for p in parts:
            if "@" in p and "." in p:
                target_emails.append(p)

    if not target_emails:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide at least one valid recipient email address.",
        )

    # Fetch real student full names from DB for all target recipients
    user_records = await db.execute(
        select(User.email, User.full_name).filter(User.email.in_(target_emails))
    )
    user_name_map = {
        row[0].strip().lower(): (row[1] or "").strip()
        for row in user_records.all()
        if row[0]
    }

    badge_type_val = payload.badge_type.value if hasattr(payload.badge_type, "value") else str(payload.badge_type or "announcement")
    sender_addr = payload.sender_address.strip() if payload.sender_address else "noreply@learny-labs.com"
    # Unsubscribe is enabled by default unless explicitly disabled
    should_unsub = True if (is_broadcast or payload.include_unsubscribe is not False) else False

    payload_dict = {
        "subject": payload.subject,
        "body": payload.body,
        "headline": payload.headline,
        "greeting": payload.greeting,
        "badge_text": payload.badge_text,
        "badge_type": badge_type_val,
        "cta_text": payload.cta_text,
        "cta_url": payload.cta_url,
        "sign_off": payload.sign_off,
        "sender_name": payload.sender_name or "Learny Labs",
        "sender_address": sender_addr,
        "include_unsubscribe": should_unsub,
    }

    # Log security audit immediately
    audit = SecurityAuditLog(
        user_email=admin_user.email,
        event_type="admin_email_broadcast_queued",
        ip_address="internal_admin_console",
        user_agent=f"Queued {len(target_emails)} recipient(s); Subject: {payload.subject[:80]}",
    )
    db.add(audit)
    await db.commit()

    # Queue background task so endpoint returns immediately
    background_tasks.add_task(
        _dispatch_emails_background_worker,
        target_emails=target_emails,
        user_name_map=user_name_map,
        payload_dict=payload_dict,
        admin_email=admin_user.email,
    )

    msg = f"Broadcast queue started successfully. Dispatching personalized emails to {len(target_emails)} recipient(s) in background."
    return {
        "success": True,
        "delivered_count": len(target_emails),
        "recipients": target_emails,
        "message": msg,
    }
