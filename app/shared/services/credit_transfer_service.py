import uuid
import logging
from typing import List, Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import or_, desc, func
from fastapi import HTTPException, status

from app.models.user import User
from app.models.credit_transfer import CreditTransfer
from app.models.payment_transaction import PaymentTransaction
from app.models.notification import Notification
from app.models.security_audit import SecurityAuditLog
from app.common.enums import NotificationType, NotificationStatus, PaymentStatus
from app.schemas.payment_schema import (
    TransferRecipientSearchItem,
    CreditTransferResponse,
    CreditTransferHistoryItem,
    UserFundsResponse,
)

logger = logging.getLogger("learny.credit_transfer_service")

MINIMUM_TRANSFER_CREDITS = 25


async def search_transfer_recipients(
    db: AsyncSession,
    current_user_id: uuid.UUID,
    query: str,
    limit: int = 15,
) -> List[TransferRecipientSearchItem]:
    """
    Searches active users by UUID, email, or full name to find valid transfer recipients.
    Prevents self-search and uses parameterized queries to guarantee zero SQL injection.
    """
    clean_query = query.strip()
    if not clean_query:
        return []

    conditions = [
        User.id != current_user_id,
        User.is_active == True,
    ]

    # Check if query is a valid UUID
    uuid_obj: Optional[uuid.UUID] = None
    try:
        uuid_obj = uuid.UUID(clean_query)
    except ValueError:
        pass

    term = f"%{clean_query}%"
    if uuid_obj:
        search_filter = or_(
            User.id == uuid_obj,
            User.email.ilike(term),
            User.full_name.ilike(term),
        )
    else:
        search_filter = or_(
            User.email.ilike(term),
            User.full_name.ilike(term),
        )

    stmt = (
        select(User)
        .where(*conditions, search_filter)
        .order_by(User.full_name.asc(), User.email.asc())
        .limit(limit)
    )

    result = await db.execute(stmt)
    users = result.scalars().all()

    return [
        TransferRecipientSearchItem(
            id=u.id,
            email=u.email,
            full_name=u.full_name,
            pic=u.pic,
        )
        for u in users
    ]


MAXIMUM_TRANSFER_CREDITS = 1_000_000


async def execute_credit_transfer(
    db: AsyncSession,
    sender: User,
    recipient_id: uuid.UUID,
    credits: int,
    note: Optional[str] = None,
    idempotency_key: Optional[str] = None,
) -> CreditTransferResponse:
    """
    Atomically transfers credits from sender to recipient with complete validation:
    - Idempotency key deduplication (prevents double transfers on network retries or double clicks).
    - Minimum 25 credits and maximum 1,000,000 credits bounds.
    - Prevents self-transfers.
    - Pessimistic row locking (`with_for_update`) to prevent concurrent double-spending race conditions.
    - Note sanitization to prevent XSS / script injection.
    - Ensures sender has sufficient credit balance.
    - Verifies active recipient.
    - Generates CreditTransfer, SecurityAuditLog, and in-app Notification.
    """
    # 0. Idempotency Check: if key provided, check if already transferred
    clean_idempotency_key = idempotency_key.strip() if idempotency_key else None
    if clean_idempotency_key:
        existing_stmt = select(CreditTransfer).where(
            CreditTransfer.sender_id == sender.id,
            CreditTransfer.idempotency_key == clean_idempotency_key,
        )
        existing_transfer = (await db.execute(existing_stmt)).scalars().first()
        if existing_transfer:
            logger.info(
                f"[Transfer Idempotency] Replay returned existing transfer {existing_transfer.id} "
                f"for sender {sender.email} with key {clean_idempotency_key}."
            )
            sender_refreshed = await db.get(User, sender.id)
            recip_refreshed = await db.get(User, existing_transfer.recipient_id)
            return CreditTransferResponse(
                transfer_id=existing_transfer.id,
                sender_id=sender.id,
                recipient_id=existing_transfer.recipient_id,
                recipient_name=recip_refreshed.full_name if recip_refreshed else None,
                recipient_email=recip_refreshed.email if recip_refreshed else "Recipient",
                credits_transferred=existing_transfer.credits,
                sender_remaining_credits=sender_refreshed.credits if sender_refreshed else 0,
                note=existing_transfer.note,
                idempotency_key=existing_transfer.idempotency_key,
                created_at=existing_transfer.created_at,
            )

    # 1. Validation: transfer bounds
    if credits < MINIMUM_TRANSFER_CREDITS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Minimum transfer amount is {MINIMUM_TRANSFER_CREDITS} credits.",
        )
    if credits > MAXIMUM_TRANSFER_CREDITS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Maximum transfer amount is {MAXIMUM_TRANSFER_CREDITS:,} credits.",
        )

    # 2. Validation: prevent transferring to self
    if sender.id == recipient_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="You cannot transfer credits to yourself.",
        )

    # 3. Note sanitization (strip tags, limit length)
    clean_note: Optional[str] = None
    if note and note.strip():
        import html
        clean_note = html.escape(note.strip())[:200]

    # 4. Refresh and lock sender row to eliminate race conditions
    sender_stmt = select(User).where(User.id == sender.id).with_for_update()
    sender_res = await db.execute(sender_stmt)
    sender_user = sender_res.scalars().first()
    if not sender_user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sender user not found.")

    sender_balance = sender_user.credits or 0
    if sender_balance < credits:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Insufficient funds. You have {sender_balance:,} credits available, but attempted to transfer {credits:,}.",
        )

    # 5. Fetch and lock recipient row
    recipient_stmt = select(User).where(User.id == recipient_id).with_for_update()
    recipient_res = await db.execute(recipient_stmt)
    recipient = recipient_res.scalars().first()
    if not recipient or not recipient.is_active:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="The recipient account does not exist or has been deactivated.",
        )

    # 6. Atomic balance adjustment
    sender_user.credits = sender_balance - credits
    recipient.credits = (recipient.credits or 0) + credits

    # 7. Record CreditTransfer
    transfer = CreditTransfer(
        id=uuid.uuid4(),
        sender_id=sender_user.id,
        recipient_id=recipient.id,
        credits=credits,
        note=clean_note,
        idempotency_key=clean_idempotency_key,
    )
    db.add(transfer)

    # 8. Record security audit entries for both sender and recipient
    db.add(SecurityAuditLog(
        user_email=sender_user.email,
        event_type="CREDIT_TRANSFER_SENT",
        ip_address=None,
        user_agent="TransferService",
    ))
    db.add(SecurityAuditLog(
        user_email=recipient.email,
        event_type="CREDIT_TRANSFER_RECEIVED",
        ip_address=None,
        user_agent="TransferService",
    ))


    # 8. Dispatch in-app notification to the recipient
    sender_display = sender_user.full_name or sender_user.email
    notif_msg = f"{sender_display} sent you {credits:,} study credits."
    if note and note.strip():
        notif_msg += f' Note: "{note.strip()}"'

    notification = Notification(
        id=uuid.uuid4(),
        type=NotificationType.GENERAL,
        status=NotificationStatus.PENDING,
        title=f"Received {credits:,} Study Credits!",
        message=notif_msg,
        sender_user_id=sender_user.id,
        recipient_user_id=recipient.id,
        is_from_admin=False,
        is_broadcast=False,
        data={
            "transfer_id": str(transfer.id),
            "credits": credits,
            "sender_email": sender_user.email,
            "sender_name": sender_user.full_name,
            "note": note,
        },
    )
    db.add(notification)

    await db.commit()
    await db.refresh(transfer)

    logger.info(
        f"[Credit Transfer] User {sender_user.email} transferred {credits} credits to {recipient.email}. "
        f"Sender remaining: {sender_user.credits}."
    )

    return CreditTransferResponse(
        transfer_id=transfer.id,
        sender_id=sender_user.id,
        recipient_id=recipient.id,
        recipient_name=recipient.full_name,
        recipient_email=recipient.email,
        credits_transferred=credits,
        sender_remaining_credits=sender_user.credits,
        note=transfer.note,
        created_at=transfer.created_at,
    )


async def get_user_transfer_history(
    db: AsyncSession,
    user_id: uuid.UUID,
    limit: int = 50,
) -> List[CreditTransferHistoryItem]:
    """
    Returns recent credit transfers sent and received by the user.
    """
    stmt = (
        select(CreditTransfer)
        .where(or_(CreditTransfer.sender_id == user_id, CreditTransfer.recipient_id == user_id))
        .order_by(desc(CreditTransfer.created_at))
        .limit(limit)
    )
    result = await db.execute(stmt)
    transfers = result.scalars().all()

    history: List[CreditTransferHistoryItem] = []
    for t in transfers:
        is_sender = t.sender_id == user_id
        direction = "sent" if is_sender else "received"
        other_user = await db.get(User, t.recipient_id if is_sender else t.sender_id)

        history.append(
            CreditTransferHistoryItem(
                transfer_id=t.id,
                direction=direction,
                other_user_name=other_user.full_name if other_user else None,
                other_user_email=other_user.email if other_user else "Deleted User",
                credits=t.credits,
                note=t.note,
                created_at=t.created_at,
            )
        )

    return history


async def get_user_funds_summary(
    db: AsyncSession,
    user: User,
) -> UserFundsResponse:
    """
    Calculates user's available funds, equivalent study session hours/minutes,
    MCQ question counts, and lifetime purchase statistics.
    """
    refreshed_user = await db.get(User, user.id)
    if refreshed_user:
        await db.refresh(refreshed_user)
    credits = refreshed_user.credits if refreshed_user else 0

    # 1 credit = 1 min live session; 60 credits = $1.00 USD; 25 credits = 150 MCQs (6 MCQs/credit)
    session_minutes = f"~{credits} Minutes Live Voice Tutoring"
    mcq_count = f"~{(credits * 6):,} MCQ Questions"
    usd_val = f"${(credits / 60.0):.2f} USD"

    # Lifetime spend metrics
    stats_stmt = (
        select(
            func.coalesce(func.sum(PaymentTransaction.amount), 0.0),
            func.count(PaymentTransaction.id),
        )
        .where(
            PaymentTransaction.user_id == user.id,
            PaymentTransaction.status == PaymentStatus.SUCCESS.value,
        )
    )
    stats_res = await db.execute(stats_stmt)
    row = stats_res.first()
    total_spent = float(row[0]) if row else 0.0
    total_purchases = int(row[1]) if row else 0

    return UserFundsResponse(
        credits=credits,
        session_minutes_estimate=session_minutes,
        mcq_questions_estimate=mcq_count,
        usd_value_estimate=usd_val,
        total_spent_usd=total_spent,
        total_purchases_count=total_purchases,
    )
