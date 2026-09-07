import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field, ConfigDict
from app.common.enums import NotificationType, NotificationStatus


# ── User inbox item (received notifications) ──

class UserInboxItem(BaseModel):
    id: uuid.UUID
    title: str
    message: str
    is_from_admin: bool
    is_read: bool = False
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class UserInboxResponse(BaseModel):
    items: List[UserInboxItem]
    total: int
    unread_count: int = 0


class UserUnreadCountResponse(BaseModel):
    unread_count: int = 0


# ── Admin inbox item (received from users) ──

class AdminInboxItem(BaseModel):
    id: uuid.UUID
    type: NotificationType
    status: NotificationStatus
    title: str
    message: str
    data: Optional[Dict[str, Any]] = None
    sender_user_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    admin_reply: Optional[str] = None
    replied_at: Optional[datetime] = None
    is_read_by_admin: bool
    created_at: datetime
    updated_at: datetime

    # Enrichment
    sender_email: Optional[str] = None
    sender_name: Optional[str] = None
    org_name: Optional[str] = None
    current_org_limit: Optional[int] = None
    current_org_students_count: Optional[int] = None

    model_config = ConfigDict(from_attributes=True)


class BaseAdminInboxResponse(BaseModel):
    total: int
    page: int
    page_size: int
    total_pages: int
    unread_count: int


class AdminInboxResponse(BaseAdminInboxResponse):
    items: List[AdminInboxItem] = Field(default_factory=list)


class AdminSendMessageRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    message: str = Field(..., min_length=1, max_length=5000)
    recipient_email: Optional[str] = Field(None, max_length=255, description="Specific user email address, or null for broadcast to all")
    recipient_user_id: Optional[uuid.UUID] = Field(None, description="Optional specific user ID fallback")


class AdminSentNotificationItem(BaseModel):
    id: uuid.UUID
    title: str
    message: str
    is_broadcast: bool
    recipient_user_id: Optional[uuid.UUID] = None
    recipient_email: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AdminSentNotificationListResponse(BaseModel):
    items: List[AdminSentNotificationItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class AdminUpdateSentNotificationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=300)
    message: str = Field(..., min_length=1, max_length=5000)


# ── Admin reply to user message ──

class AdminReplyRequest(BaseModel):
    reply: str = Field(..., min_length=1, max_length=5000)
    status: Optional[NotificationStatus] = None
    update_org_limit: Optional[int] = Field(None, ge=1, le=100000)


# ── Org limit increase request (kept for that specific feature) ──

class OrgLimitIncreaseRequest(BaseModel):
    requested_limit: int = Field(..., ge=1, le=100000)
    message: str = Field(..., min_length=5, max_length=3000)


# ── Legacy schemas kept for backward compat ──

class NotificationListItem(AdminInboxItem):
    """Full admin notification item with all enrichment fields."""
    replied_by_admin_id: Optional[uuid.UUID] = None
    is_read_by_user: bool = False
    org_email_slug: Optional[str] = None


class NotificationListResponse(BaseAdminInboxResponse):
    """Extended response with extra counters."""
    items: List[NotificationListItem] = Field(default_factory=list)
    pending_limit_requests_count: int = 0


class OrgNotificationListItem(BaseModel):
    id: uuid.UUID
    type: NotificationType
    status: NotificationStatus
    title: str
    message: str
    data: Optional[Dict[str, Any]] = None
    admin_reply: Optional[str] = None
    replied_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class OrgNotificationListResponse(BaseModel):
    items: List[OrgNotificationListItem]
    total: int


class NotificationReplyRequest(BaseModel):
    reply: str = Field(..., min_length=1, max_length=5000)
    status: Optional[NotificationStatus] = None
    update_org_limit: Optional[int] = Field(None, ge=1, le=100000)


class NotificationStatusUpdateRequest(BaseModel):
    status: NotificationStatus
