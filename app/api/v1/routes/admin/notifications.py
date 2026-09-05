import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Request, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.common.enums import AdminNotificationStatusFilter, AdminNotificationTypeFilter
from app.schemas.notification_schema import (
    NotificationListItem,
    NotificationListResponse,
    NotificationReplyRequest,
    NotificationStatusUpdateRequest,
    AdminSendMessageRequest,
    AdminSentNotificationItem,
    AdminSentNotificationListResponse,
    AdminUpdateSentNotificationRequest,
)
from app.shared.services.notification_service import (
    list_admin_notifications,
    get_admin_notification_detail,
    reply_admin_notification,
    update_notification_status,
    delete_admin_notification,
    admin_send_message,
    list_admin_sent_notifications,
    admin_update_sent_notification,
)
from app.core.rate_limiter import limiter

router = APIRouter()


@router.get("", response_model=NotificationListResponse)
@limiter.limit("60/minute")
async def get_admin_notifications(
    request: Request,
    search: Optional[str] = Query(None),
    status: AdminNotificationStatusFilter = Query(AdminNotificationStatusFilter.ALL),
    type: AdminNotificationTypeFilter = Query(AdminNotificationTypeFilter.ALL),
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """List all user-sent notifications in admin inbox."""
    return await list_admin_notifications(
        db=db, search=search, status_filter=status, type_filter=type, page=page, page_size=page_size,
    )


@router.get("/sent", response_model=AdminSentNotificationListResponse)
@limiter.limit("60/minute")
async def get_sent_notifications(
    request: Request,
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(15, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """List all notifications sent/posted by admins."""
    return await list_admin_sent_notifications(
        db=db, search=search, page=page, page_size=page_size
    )


@router.patch("/sent/{notification_id}", response_model=AdminSentNotificationItem)
@limiter.limit("30/minute")
async def update_sent_notification(
    request: Request,
    notification_id: uuid.UUID,
    body: AdminUpdateSentNotificationRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """Edit a sent announcement/notification."""
    return await admin_update_sent_notification(
        db=db,
        notification_id=notification_id,
        title=body.title,
        message=body.message,
    )


@router.get("/{notification_id}", response_model=NotificationListItem)
@limiter.limit("60/minute")
async def get_notification_details(
    request: Request,
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """Get notification detail and mark as read."""
    return await get_admin_notification_detail(db=db, notification_id=notification_id)


@router.post("/{notification_id}/reply", response_model=NotificationListItem)
@limiter.limit("30/minute")
async def reply_to_notification(
    request: Request,
    notification_id: uuid.UUID,
    reply_data: NotificationReplyRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """Reply to a user notification. Creates a notification in the user's inbox."""
    return await reply_admin_notification(
        db=db,
        notification_id=notification_id,
        reply_text=reply_data.reply,
        current_admin_id=current_admin.id,
        new_status=reply_data.status,
        update_org_limit=reply_data.update_org_limit,
    )


@router.patch("/{notification_id}/status", response_model=NotificationListItem)
@limiter.limit("60/minute")
async def update_status(
    request: Request,
    notification_id: uuid.UUID,
    status_data: NotificationStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """Update notification status."""
    return await update_notification_status(
        db=db, notification_id=notification_id, new_status=status_data.status,
    )


@router.delete("/{notification_id}")
@limiter.limit("60/minute")
async def delete_notification(
    request: Request,
    notification_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """Soft-delete a notification from admin inbox."""
    await delete_admin_notification(db=db, notification_id=notification_id)
    return {"message": "Notification deleted"}


@router.post("/send")
@limiter.limit("30/minute")
async def send_message(
    request: Request,
    body: AdminSendMessageRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """Send a message to a specific user (via email or ID) or broadcast to all users."""
    notification = await admin_send_message(
        db=db,
        admin_user_id=current_admin.id,
        title=body.title,
        message=body.message,
        recipient_email=body.recipient_email,
        recipient_user_id=body.recipient_user_id,
    )
    target = "all users" if notification.is_broadcast else (body.recipient_email or f"user {body.recipient_user_id}")
    return {"message": f"Message sent to {target}", "notification_id": str(notification.id)}
