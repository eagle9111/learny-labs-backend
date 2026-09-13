import uuid
import random
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any, List
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_, desc, update, delete, and_, case
from sqlalchemy.engine import CursorResult
from sqlalchemy.orm import selectinload

from app.core.config import get_settings
from app.models.notification import Notification
from app.models.user_notification_state import UserNotificationState
from app.models.organization import Organization
from app.models.user import User
from app.common.enums import (
    NotificationType,
    NotificationStatus,
    AdminNotificationStatusFilter,
    AdminNotificationTypeFilter,
)
from app.schemas.notification_schema import (
    UserInboxItem,
    UserInboxResponse,
    AdminInboxItem,
    AdminInboxResponse,
    AdminSentNotificationItem,
    AdminSentNotificationListResponse,
    NotificationListItem,
    NotificationListResponse,
    OrgNotificationListItem,
    OrgNotificationListResponse,
)
from app.shared.services.storage_cleanup_service import purge_notification_storage_assets


# ── Generic create ──

async def create_notification(
    db: AsyncSession,
    type: NotificationType,
    title: str,
    message: str,
    data: Optional[Dict[str, Any]] = None,
    sender_user_id: Optional[uuid.UUID] = None,
    organization_id: Optional[uuid.UUID] = None,
    recipient_user_id: Optional[uuid.UUID] = None,
    is_from_admin: bool = False,
    is_broadcast: bool = False,
) -> Notification:
    notification = Notification(
        type=type,
        status=NotificationStatus.PENDING,
        title=title,
        message=message,
        data=data or {},
        sender_user_id=sender_user_id,
        organization_id=organization_id,
        recipient_user_id=recipient_user_id,
        is_from_admin=is_from_admin,
        is_broadcast=is_broadcast,
        is_read_by_admin=is_from_admin,
        is_read_by_user=not is_from_admin,
    )
    db.add(notification)
    await db.commit()
    await db.refresh(notification)
    return notification


settings = get_settings()

# Probabilistically run cleanup on user inbox access (1-in-50 requests) to keep table small
CLEANUP_NOTIFICATION_PROBABILITY = 0.02


async def cleanup_old_notifications(
    db: AsyncSession,
    retention_days: Optional[int] = None,
) -> int:
    """Purge notifications older than retention_days to prevent database bloat.
    
    Associated UserNotificationState records are deleted automatically via ON DELETE CASCADE.
    """
    days = retention_days if retention_days is not None else settings.NOTIFICATION_RETENTION_DAYS
    cutoff = datetime.now(timezone.utc) - timedelta(days=days)

    result = await db.execute(
        delete(Notification).where(
            Notification.created_at < cutoff,
            or_(
                Notification.is_broadcast == True,
                Notification.is_from_admin == True,
            ),
        )
    )
    await db.commit()
    if isinstance(result, CursorResult) and result.rowcount is not None and result.rowcount >= 0:
        return result.rowcount
    return 0


async def maybe_cleanup_old_notifications(db: AsyncSession) -> None:
    """Probabilistically purge old notifications to keep database small without extra cron."""
    if random.random() > CLEANUP_NOTIFICATION_PROBABILITY:
        return
    try:
        await cleanup_old_notifications(db)
    except Exception:
        pass


# ── User inbox: received notifications only ──

async def get_user_inbox(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> UserInboxResponse:
    """Get all notifications received by this user within the retention window.
    
    Each user maintains their own independent read and deleted status.
    """
    await maybe_cleanup_old_notifications(db)

    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.NOTIFICATION_RETENTION_DAYS)

    effective_is_deleted = case(
        (Notification.is_deleted_by_admin == True, True),
        (Notification.is_deleted_by_user == True, True),
        (UserNotificationState.id.isnot(None), UserNotificationState.is_deleted),
        else_=False,
    )

    query = (
        select(Notification, UserNotificationState)
        .outerjoin(
            UserNotificationState,
            and_(
                UserNotificationState.notification_id == Notification.id,
                UserNotificationState.user_id == user_id,
            ),
        )
        .filter(
            Notification.is_from_admin == True,
            Notification.created_at >= cutoff,
            or_(
                Notification.recipient_user_id == user_id,
                Notification.is_broadcast == True,
            ),
            effective_is_deleted == False,
        )
        .order_by(desc(Notification.created_at))
    )
    result = await db.execute(query)
    rows = result.all()

    items = []
    unread_count = 0
    for n, state in rows:
        if state is not None:
            is_read = state.is_read
        elif n.is_broadcast:
            is_read = False
        else:
            is_read = n.is_read_by_user

        if not is_read:
            unread_count += 1

        items.append(
            UserInboxItem(
                id=n.id,
                title=n.title,
                message=n.message,
                is_from_admin=n.is_from_admin,
                is_read=is_read,
                created_at=n.created_at,
            )
        )

    return UserInboxResponse(items=items, total=len(items), unread_count=unread_count)


async def get_user_unread_count(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> int:
    """Get count of unread notifications for a user within retention window."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.NOTIFICATION_RETENTION_DAYS)

    effective_is_read = case(
        (UserNotificationState.id.isnot(None), UserNotificationState.is_read),
        (Notification.is_broadcast == True, False),
        else_=Notification.is_read_by_user,
    )

    effective_is_deleted = case(
        (Notification.is_deleted_by_admin == True, True),
        (Notification.is_deleted_by_user == True, True),
        (UserNotificationState.id.isnot(None), UserNotificationState.is_deleted),
        else_=False,
    )

    query = (
        select(func.count(Notification.id))
        .outerjoin(
            UserNotificationState,
            and_(
                UserNotificationState.notification_id == Notification.id,
                UserNotificationState.user_id == user_id,
            ),
        )
        .filter(
            Notification.is_from_admin == True,
            Notification.created_at >= cutoff,
            or_(
                Notification.recipient_user_id == user_id,
                Notification.is_broadcast == True,
            ),
            effective_is_deleted == False,
            effective_is_read == False,
        )
    )
    result = await db.execute(query)
    return result.scalar_one_or_none() or 0


async def mark_user_notification_read(
    db: AsyncSession,
    user_id: uuid.UUID,
    notification_id: uuid.UUID,
) -> None:
    """Mark a notification as read for this user specifically."""
    result = await db.execute(
        select(Notification).filter(
            Notification.id == notification_id,
            Notification.is_from_admin == True,
            Notification.is_deleted_by_admin == False,
            Notification.is_deleted_by_user == False,
            or_(
                Notification.recipient_user_id == user_id,
                Notification.is_broadcast == True,
            ),
        )
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    state_res = await db.execute(
        select(UserNotificationState).filter(
            UserNotificationState.user_id == user_id,
            UserNotificationState.notification_id == notification_id,
        )
    )
    state = state_res.scalars().first()
    now_utc = datetime.now(timezone.utc)

    if state:
        state.is_read = True
        state.read_at = now_utc
    else:
        state = UserNotificationState(
            user_id=user_id,
            notification_id=notification_id,
            is_read=True,
            is_deleted=False,
            read_at=now_utc,
        )
        db.add(state)

    if n.recipient_user_id == user_id:
        n.is_read_by_user = True

    await db.commit()


async def mark_all_user_notifications_read(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> None:
    """Mark all active notifications received by user as read for this user specifically."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=settings.NOTIFICATION_RETENTION_DAYS)

    effective_is_deleted = case(
        (Notification.is_deleted_by_admin == True, True),
        (Notification.is_deleted_by_user == True, True),
        (UserNotificationState.id.isnot(None), UserNotificationState.is_deleted),
        else_=False,
    )

    query = (
        select(Notification, UserNotificationState)
        .outerjoin(
            UserNotificationState,
            and_(
                UserNotificationState.notification_id == Notification.id,
                UserNotificationState.user_id == user_id,
            ),
        )
        .filter(
            Notification.is_from_admin == True,
            Notification.created_at >= cutoff,
            or_(
                Notification.recipient_user_id == user_id,
                Notification.is_broadcast == True,
            ),
            effective_is_deleted == False,
        )
    )
    result = await db.execute(query)
    rows = result.all()
    now_utc = datetime.now(timezone.utc)

    for n, state in rows:
        if state:
            if not state.is_read:
                state.is_read = True
                state.read_at = now_utc
        else:
            is_unread = True if n.is_broadcast else (not n.is_read_by_user)
            if is_unread:
                new_state = UserNotificationState(
                    user_id=user_id,
                    notification_id=n.id,
                    is_read=True,
                    is_deleted=False,
                    read_at=now_utc,
                )
                db.add(new_state)

        if n.recipient_user_id == user_id:
            n.is_read_by_user = True

    await db.commit()


async def delete_user_notification(
    db: AsyncSession,
    user_id: uuid.UUID,
    notification_id: uuid.UUID,
) -> None:
    """Soft-delete a notification from user's inbox (isolated per user)."""
    result = await db.execute(
        select(Notification).filter(
            Notification.id == notification_id,
            Notification.is_from_admin == True,
            Notification.is_deleted_by_admin == False,
            or_(
                Notification.recipient_user_id == user_id,
                Notification.is_broadcast == True,
            ),
        )
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    state_res = await db.execute(
        select(UserNotificationState).filter(
            UserNotificationState.user_id == user_id,
            UserNotificationState.notification_id == notification_id,
        )
    )
    state = state_res.scalars().first()

    if state:
        state.is_deleted = True
    else:
        state = UserNotificationState(
            user_id=user_id,
            notification_id=notification_id,
            is_read=True,
            is_deleted=True,
        )
        db.add(state)

    if n.recipient_user_id == user_id:
        n.is_deleted_by_user = True

    await db.commit()


# ── Admin inbox: received from users ──

async def list_admin_notifications(
    db: AsyncSession,
    search: Optional[str] = None,
    status_filter: AdminNotificationStatusFilter = AdminNotificationStatusFilter.ALL,
    type_filter: AdminNotificationTypeFilter = AdminNotificationTypeFilter.ALL,
    page: int = 1,
    page_size: int = 15,
) -> NotificationListResponse:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    # Unread count
    unread_res = await db.execute(
        select(func.count(Notification.id)).filter(
            Notification.is_read_by_admin == False,
            Notification.is_from_admin == False,
            Notification.is_deleted_by_admin == False,
        )
    )
    unread_count = unread_res.scalar() or 0

    # Base query: only user-sent notifications that have not yet been replied to and not deleted
    query = (
        select(Notification)
        .options(
            selectinload(Notification.organization),
            selectinload(Notification.sender_user),
        )
        .filter(
            Notification.is_from_admin == False,
            Notification.is_deleted_by_admin == False,
            Notification.admin_reply == None,
        )
        .order_by(desc(Notification.created_at))
    )

    if status_filter != AdminNotificationStatusFilter.ALL:
        query = query.filter(Notification.status == status_filter.value)

    if type_filter != AdminNotificationTypeFilter.ALL:
        query = query.filter(Notification.type == type_filter.value)

    if search:
        search_pattern = f"%{search.strip().lower()}%"
        query = query.outerjoin(Organization, Notification.organization_id == Organization.id)
        query = query.outerjoin(User, Notification.sender_user_id == User.id)
        query = query.filter(
            or_(
                func.lower(Notification.title).ilike(search_pattern),
                func.lower(Notification.message).ilike(search_pattern),
                func.lower(Organization.org_name).ilike(search_pattern),
                func.lower(User.email).ilike(search_pattern),
                func.lower(User.full_name).ilike(search_pattern),
            )
        )

    # Count
    count_query = select(func.count(Notification.id)).filter(
        Notification.is_from_admin == False,
        Notification.is_deleted_by_admin == False,
        Notification.admin_reply == None,
    )
    if status_filter != AdminNotificationStatusFilter.ALL:
        count_query = count_query.filter(Notification.status == status_filter.value)
    if type_filter != AdminNotificationTypeFilter.ALL:
        count_query = count_query.filter(Notification.type == type_filter.value)
    if search:
        search_pattern = f"%{search.strip().lower()}%"
        count_query = count_query.outerjoin(Organization, Notification.organization_id == Organization.id)
        count_query = count_query.outerjoin(User, Notification.sender_user_id == User.id)
        count_query = count_query.filter(
            or_(
                func.lower(Notification.title).ilike(search_pattern),
                func.lower(Notification.message).ilike(search_pattern),
                func.lower(Organization.org_name).ilike(search_pattern),
                func.lower(User.email).ilike(search_pattern),
                func.lower(User.full_name).ilike(search_pattern),
            )
        )

    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0
    total_pages = max(1, (total + page_size - 1) // page_size)

    result = await db.execute(query.offset(offset).limit(page_size))
    notifications = result.scalars().all()

    # Org student counts
    org_ids = [n.organization_id for n in notifications if n.organization_id]
    org_student_counts: Dict[uuid.UUID, int] = {}
    if org_ids:
        counts_res = await db.execute(
            select(User.organization_id, func.count(User.id))
            .filter(User.organization_id.in_(org_ids))
            .group_by(User.organization_id)
        )
        for org_id, cnt in counts_res.all():
            if org_id:
                org_student_counts[org_id] = cnt

    items: List[NotificationListItem] = []
    for n in notifications:
        sender_email = n.sender_user.email if n.sender_user else None
        sender_name = n.sender_user.full_name if n.sender_user else None
        if not sender_email and n.data and "sender_email" in n.data:
            sender_email = str(n.data["sender_email"])
        if not sender_email and n.data and "from_user_email" in n.data:
            sender_email = str(n.data["from_user_email"])

        org_name = n.organization.org_name if n.organization else None
        org_email_slug = n.organization.org_email_slug if n.organization else None
        current_org_limit = n.organization.max_students if n.organization else None
        current_org_students_count = org_student_counts.get(n.organization_id, 0) if n.organization_id else None

        items.append(
            NotificationListItem(
                id=n.id,
                type=n.type,
                status=n.status,
                title=n.title,
                message=n.message,
                data=n.data,
                sender_user_id=n.sender_user_id,
                organization_id=n.organization_id,
                admin_reply=n.admin_reply,
                replied_at=n.replied_at,
                replied_by_admin_id=n.replied_by_admin_id,
                is_read_by_admin=n.is_read_by_admin,
                is_read_by_user=n.is_read_by_user,
                created_at=n.created_at,
                updated_at=n.updated_at,
                sender_email=sender_email,
                sender_name=sender_name,
                org_name=org_name,
                org_email_slug=org_email_slug,
                current_org_limit=current_org_limit,
                current_org_students_count=current_org_students_count,
            )
        )

    return NotificationListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        unread_count=unread_count,
        pending_limit_requests_count=0,
    )


async def get_admin_notification_detail(
    db: AsyncSession,
    notification_id: uuid.UUID,
) -> NotificationListItem:
    result = await db.execute(
        select(Notification)
        .options(
            selectinload(Notification.organization),
            selectinload(Notification.sender_user),
        )
        .filter(Notification.id == notification_id)
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    if not n.is_read_by_admin:
        n.is_read_by_admin = True
        await db.commit()
        await db.refresh(n)

    current_org_students_count = None
    if n.organization_id:
        cnt_res = await db.execute(
            select(func.count(User.id)).filter(User.organization_id == n.organization_id)
        )
        current_org_students_count = cnt_res.scalar() or 0

    sender_email = n.sender_user.email if n.sender_user else None
    sender_name = n.sender_user.full_name if n.sender_user else None
    if not sender_email and n.data and "sender_email" in n.data:
        sender_email = str(n.data["sender_email"])
    if not sender_email and n.data and "from_user_email" in n.data:
        sender_email = str(n.data["from_user_email"])

    org_name = n.organization.org_name if n.organization else None
    org_email_slug = n.organization.org_email_slug if n.organization else None
    current_org_limit = n.organization.max_students if n.organization else None

    return NotificationListItem(
        id=n.id,
        type=n.type,
        status=n.status,
        title=n.title,
        message=n.message,
        data=n.data,
        sender_user_id=n.sender_user_id,
        organization_id=n.organization_id,
        admin_reply=n.admin_reply,
        replied_at=n.replied_at,
        replied_by_admin_id=n.replied_by_admin_id,
        is_read_by_admin=n.is_read_by_admin,
        is_read_by_user=n.is_read_by_user,
        created_at=n.created_at,
        updated_at=n.updated_at,
        sender_email=sender_email,
        sender_name=sender_name,
        org_name=org_name,
        org_email_slug=org_email_slug,
        current_org_limit=current_org_limit,
        current_org_students_count=current_org_students_count,
    )


async def reply_admin_notification(
    db: AsyncSession,
    notification_id: uuid.UUID,
    reply_text: str,
    current_admin_id: uuid.UUID,
    new_status: Optional[NotificationStatus] = None,
    update_org_limit: Optional[int] = None,
) -> NotificationListItem:
    result = await db.execute(
        select(Notification)
        .options(
            selectinload(Notification.organization),
            selectinload(Notification.sender_user),
        )
        .filter(Notification.id == notification_id)
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    # Update the original notification
    n.admin_reply = reply_text.strip()
    n.replied_at = datetime.now(timezone.utc)
    n.replied_by_admin_id = current_admin_id
    n.is_read_by_admin = True
    n.is_read_by_user = False

    if new_status:
        n.status = new_status
    else:
        n.status = NotificationStatus.REPLIED

    if update_org_limit is not None and n.organization_id:
        org_res = await db.execute(
            select(Organization).filter(Organization.id == n.organization_id)
        )
        org = org_res.scalars().first()
        if org:
            org.max_students = update_org_limit
            n.status = NotificationStatus.RESOLVED

    # Create a notification for the user so they see the reply in their inbox
    if n.sender_user_id:
        reply_notification = Notification(
            type=NotificationType.GENERAL,
            status=NotificationStatus.RESOLVED,
            title=f"Re: {n.title}",
            message=reply_text.strip(),
            data={"original_notification_id": str(notification_id)},
            sender_user_id=current_admin_id,
            recipient_user_id=n.sender_user_id,
            organization_id=n.organization_id,
            parent_id=notification_id,
            is_from_admin=True,
            is_broadcast=False,
            is_read_by_admin=True,
            is_read_by_user=False,
        )
        db.add(reply_notification)

    await db.commit()
    await db.refresh(n)
    return await get_admin_notification_detail(db, notification_id)


async def delete_admin_notification(
    db: AsyncSession,
    notification_id: uuid.UUID,
) -> None:
    result = await db.execute(
        select(Notification).filter(Notification.id == notification_id)
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    # 1. Purge any R2 attachments from this notification or its reply chain
    await purge_notification_storage_assets(db, notification_id)

    # 2. Delete any replies belonging to this notification
    await db.execute(delete(Notification).where(Notification.parent_id == notification_id))

    # 3. Permanently delete the notification (cascades to user_notification_states for all users)
    await db.delete(n)
    await db.commit()


async def list_admin_sent_notifications(
    db: AsyncSession,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 15,
) -> AdminSentNotificationListResponse:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    query = (
        select(Notification)
        .options(selectinload(Notification.recipient_user))
        .filter(
            Notification.is_from_admin == True,
            Notification.is_deleted_by_admin == False,
        )
        .order_by(desc(Notification.created_at))
    )

    if search:
        search_pattern = f"%{search.strip().lower()}%"
        query = query.outerjoin(User, Notification.recipient_user_id == User.id)
        query = query.filter(
            or_(
                func.lower(Notification.title).ilike(search_pattern),
                func.lower(Notification.message).ilike(search_pattern),
                func.lower(User.email).ilike(search_pattern),
            )
        )

    count_query = select(func.count(Notification.id)).filter(
        Notification.is_from_admin == True,
        Notification.is_deleted_by_admin == False,
    )
    if search:
        search_pattern = f"%{search.strip().lower()}%"
        count_query = count_query.outerjoin(User, Notification.recipient_user_id == User.id)
        count_query = count_query.filter(
            or_(
                func.lower(Notification.title).ilike(search_pattern),
                func.lower(Notification.message).ilike(search_pattern),
                func.lower(User.email).ilike(search_pattern),
            )
        )

    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    results = await db.execute(query.offset(offset).limit(page_size))
    notifications = results.scalars().all()

    items = []
    for n in notifications:
        recipient_email = None
        if n.recipient_user:
            recipient_email = n.recipient_user.email
        elif n.data and isinstance(n.data, dict) and n.data.get("target_email"):
            recipient_email = n.data.get("target_email")

        items.append(
            AdminSentNotificationItem(
                id=n.id,
                title=n.title,
                message=n.message,
                is_broadcast=n.is_broadcast,
                recipient_user_id=n.recipient_user_id,
                recipient_email=recipient_email,
                created_at=n.created_at,
                updated_at=n.updated_at,
            )
        )

    total_pages = max(1, (total + page_size - 1) // page_size)
    return AdminSentNotificationListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


async def admin_update_sent_notification(
    db: AsyncSession,
    notification_id: uuid.UUID,
    title: str,
    message: str,
) -> AdminSentNotificationItem:
    result = await db.execute(
        select(Notification)
        .options(selectinload(Notification.recipient_user))
        .filter(
            Notification.id == notification_id,
            Notification.is_from_admin == True,
            Notification.is_deleted_by_admin == False,
        )
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    n.title = title.strip()
    n.message = message.strip()
    await db.commit()
    await db.refresh(n)

    recipient_email = None
    if n.recipient_user:
        recipient_email = n.recipient_user.email
    elif n.data and isinstance(n.data, dict) and n.data.get("target_email"):
        recipient_email = n.data.get("target_email")

    return AdminSentNotificationItem(
        id=n.id,
        title=n.title,
        message=n.message,
        is_broadcast=n.is_broadcast,
        recipient_user_id=n.recipient_user_id,
        recipient_email=recipient_email,
        created_at=n.created_at,
        updated_at=n.updated_at,
    )


async def admin_send_message(
    db: AsyncSession,
    admin_user_id: uuid.UUID,
    title: str,
    message: str,
    recipient_email: Optional[str] = None,
    recipient_user_id: Optional[uuid.UUID] = None,
) -> Notification:
    """Admin sends a message to a specific user (via email or ID) or broadcasts to all users."""
    if recipient_email and recipient_email.strip():
        clean_email = recipient_email.strip().lower()
        res = await db.execute(select(User).filter(User.email == clean_email))
        target_user = res.scalars().first()
        if not target_user:
            raise HTTPException(
                status_code=404,
                detail=f"No account found with email '{recipient_email.strip()}'"
            )
        recipient_user_id = target_user.id

    is_broadcast = recipient_user_id is None

    notification = Notification(
        type=NotificationType.GENERAL,
        status=NotificationStatus.RESOLVED,
        title=title,
        message=message,
        data={"target_email": recipient_email} if recipient_email else {},
        sender_user_id=admin_user_id,
        recipient_user_id=recipient_user_id,
        is_from_admin=True,
        is_broadcast=is_broadcast,
        is_read_by_admin=True,
        is_read_by_user=False,
    )
    db.add(notification)
    await db.commit()
    await db.refresh(notification)
    return notification


async def update_notification_status(
    db: AsyncSession,
    notification_id: uuid.UUID,
    new_status: NotificationStatus,
) -> NotificationListItem:
    result = await db.execute(
        select(Notification).filter(Notification.id == notification_id)
    )
    n = result.scalars().first()
    if not n:
        raise HTTPException(status_code=404, detail="Notification not found")

    n.status = new_status
    await db.commit()
    await db.refresh(n)
    return await get_admin_notification_detail(db, notification_id)


# ── Org-specific: limit request and org notifications ──

async def create_org_limit_request(
    db: AsyncSession,
    org: Organization,
    user: User,
    requested_limit: int,
    message: str,
) -> Notification:
    cnt_res = await db.execute(
        select(func.count(User.id)).filter(User.organization_id == org.id)
    )
    current_students_count = cnt_res.scalar() or 0

    title = f"Seat Limit Increase Request ({org.max_students} → {requested_limit}) - {org.org_name}"

    notification_data = {
        "requested_limit": requested_limit,
        "current_limit": org.max_students,
        "current_students_count": current_students_count,
        "org_name": org.org_name,
        "org_slug": org.org_email_slug,
        "sender_email": user.email,
        "sender_name": user.full_name or org.org_name,
    }

    notification = Notification(
        type=NotificationType.LIMIT_INCREASE_REQUEST,
        status=NotificationStatus.PENDING,
        title=title,
        message=message.strip(),
        data=notification_data,
        sender_user_id=user.id,
        organization_id=org.id,
        is_from_admin=False,
        is_broadcast=False,
        is_read_by_admin=False,
        is_read_by_user=True,
    )
    db.add(notification)
    await db.commit()
    await db.refresh(notification)
    return notification


async def get_org_notifications(
    db: AsyncSession,
    org_id: uuid.UUID,
) -> OrgNotificationListResponse:
    result = await db.execute(
        select(Notification)
        .filter(
            Notification.organization_id == org_id,
            Notification.is_from_admin == False,
        )
        .order_by(desc(Notification.created_at))
    )
    notifications = result.scalars().all()

    items = [
        OrgNotificationListItem(
            id=n.id,
            type=n.type,
            status=n.status,
            title=n.title,
            message=n.message,
            data=n.data,
            admin_reply=n.admin_reply,
            replied_at=n.replied_at,
            created_at=n.created_at,
        )
        for n in notifications
    ]

    return OrgNotificationListResponse(items=items, total=len(items))
