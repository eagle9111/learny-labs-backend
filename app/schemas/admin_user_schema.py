from pydantic import BaseModel, Field, ConfigDict
from uuid import UUID
from typing import Optional, List
from datetime import datetime
from app.common.enums import OrgUserRole, AdminUserStatusFilter, AdminUserAccountTypeFilter

class AdminUserListItem(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str] = None
    pic: Optional[str] = None
    role: OrgUserRole
    is_active: bool
    organization_id: Optional[UUID] = None
    organization_name: Optional[str] = None
    is_org_owner: bool = False
    owned_organization_name: Optional[str] = None
    sessions_count: int = 0
    quizzes_count: int = 0
    daily_tokens_consumed_today: int = 0
    total_tokens_consumed: int = 0

    model_config = ConfigDict(from_attributes=True)


class AdminUserListResponse(BaseModel):
    items: List[AdminUserListItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class AdminUserDetailsResponse(BaseModel):
    id: UUID
    email: str
    full_name: Optional[str] = None
    pic: Optional[str] = None
    role: OrgUserRole
    is_active: bool
    organization_id: Optional[UUID] = None
    organization_name: Optional[str] = None
    is_org_owner: bool = False
    owned_organization_id: Optional[UUID] = None
    owned_organization_name: Optional[str] = None
    owned_organization_verified: Optional[bool] = None
    sessions_count: int = 0
    projects_count: int = 0
    quizzes_count: int = 0
    daily_tokens_consumed_today: int = 0
    total_tokens_consumed: int = 0
    learning_style: Optional[str] = None
    preferred_pace: Optional[str] = None
    teaching_approach: Optional[str] = None
    providers: List[str] = []

    model_config = ConfigDict(from_attributes=True)


class AdminUserStatusUpdateRequest(BaseModel):
    is_active: bool = Field(..., description="Target active status for the user")


class AdminUserUpdateRequest(BaseModel):
    full_name: Optional[str] = Field(None, min_length=1, max_length=100, description="Full name of user")
    role: Optional[OrgUserRole] = Field(None, description="Role of user")
    is_active: Optional[bool] = Field(None, description="Active status")
    organization_id: Optional[UUID] = Field(None, description="Organization ID or null for standalone")


class AdminUserCreateRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=255, description="User email address")
    password: str = Field(..., min_length=8, max_length=128, description="Initial password")
    full_name: Optional[str] = Field(None, min_length=1, max_length=100, description="Full name")
    role: OrgUserRole = Field(OrgUserRole.STUDENT, description="User role")
    organization_id: Optional[UUID] = Field(None, description="Organization ID if applicable")
    is_active: bool = Field(True, description="Account active status")
