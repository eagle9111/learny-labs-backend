from pydantic import BaseModel, Field, ConfigDict
from uuid import UUID
from typing import Optional, List
from datetime import datetime
from app.common.enums import AdminOrgStatusFilter


class AdminOrgStudentItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    full_name: Optional[str] = None
    email: str
    is_active: bool
    sessions_count: int = 0
    total_study_minutes: float = 0.0
    created_at: Optional[datetime] = None


class AdminOrgListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    org_name: str
    org_email_slug: str
    verification_email: str
    logo_url: Optional[str] = None
    website_url: Optional[str] = None
    is_verified: bool
    is_rejected: bool = False
    rejection_reason: Optional[str] = None
    rejected_at: Optional[datetime] = None
    is_active: bool
    max_students: int
    students_count: int = 0
    owner_name: Optional[str] = None
    owner_email: str
    created_at: Optional[datetime] = None


class AdminOrgListResponse(BaseModel):
    items: List[AdminOrgListItem]
    total: int
    page: int
    page_size: int
    total_pages: int
    active_count: int = 0
    not_activated_count: int = 0
    pending_count: int = 0
    rejected_count: int = 0


class AdminOrgDetailResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    user_id: UUID
    org_name: str
    org_email_slug: str
    verification_email: str
    logo_url: Optional[str] = None
    website_url: Optional[str] = None
    is_verified: bool
    is_rejected: bool = False
    rejection_reason: Optional[str] = None
    rejected_at: Optional[datetime] = None
    is_active: bool
    max_students: int
    students_count: int = 0
    owner_name: Optional[str] = None
    owner_email: str
    created_at: Optional[datetime] = None
    students: List[AdminOrgStudentItem] = []


class AdminOrgStatusUpdateRequest(BaseModel):
    is_active: bool = Field(..., description="Target active status for the organization")


class AdminOrgLimitUpdateRequest(BaseModel):
    max_students: int = Field(..., ge=1, le=100000, description="New max students capacity")


class AdminOrgRejectRequest(BaseModel):
    reason: Optional[str] = Field(None, max_length=1000, description="Optional explanation for rejection")


class AdminOrgStudentUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=1, max_length=100)
    is_active: Optional[bool] = None

