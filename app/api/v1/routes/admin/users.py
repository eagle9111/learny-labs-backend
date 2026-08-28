import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Request, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.common.enums import AdminUserStatusFilter, AdminUserAccountTypeFilter
from app.schemas.admin_user_schema import (
    AdminUserListResponse,
    AdminUserDetailsResponse,
    AdminUserStatusUpdateRequest,
    AdminUserUpdateRequest,
    AdminUserCreateRequest,
    AdminUserListItem,
)
from app.shared.services.admin_user_service import (
    list_admin_users,
    get_admin_user_details,
    set_admin_user_status,
    update_admin_user,
    delete_admin_user,
    create_admin_user,
)
from app.core.rate_limiter import limiter

router = APIRouter()


@router.get("", response_model=AdminUserListResponse)
@limiter.limit("60/minute")
async def get_admin_users(
    request: Request,
    search: Optional[str] = Query(None, description="Search term for name or email"),
    status: AdminUserStatusFilter = Query(AdminUserStatusFilter.ALL, description="Filter by status (active/blocked/all)"),
    account_type: AdminUserAccountTypeFilter = Query(AdminUserAccountTypeFilter.ALL, description="Filter by account type"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(10, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    List registered users with search, role filters, and status filters.
    Requires Superadmin privileges.
    """
    return await list_admin_users(
        db=db,
        search=search,
        status_filter=status,
        account_type_filter=account_type,
        page=page,
        page_size=page_size,
    )


@router.get("/{user_id}", response_model=AdminUserDetailsResponse)
@limiter.limit("60/minute")
async def get_admin_user_by_id(
    request: Request,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Get detailed profile, organization membership, and statistics for a specific user.
    Requires Superadmin privileges.
    """
    return await get_admin_user_details(db=db, user_id=user_id)


@router.post("", response_model=AdminUserListItem, status_code=201)
@limiter.limit("20/minute")
async def create_user_as_admin(
    request: Request,
    create_data: AdminUserCreateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Create a new user account directly from the Admin Portal.
    Requires Superadmin privileges.
    """
    user = await create_admin_user(db=db, create_data=create_data)
    return AdminUserListItem(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        pic=user.pic,
        role=user.role,
        is_active=user.is_active,
        organization_id=user.organization_id,
        organization_name=None,
        is_org_owner=False,
        sessions_count=0,
        quizzes_count=0,
    )


@router.patch("/{user_id}/status", response_model=AdminUserListItem)
@limiter.limit("60/minute")
async def toggle_user_active_status(
    request: Request,
    user_id: uuid.UUID,
    status_data: AdminUserStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Toggle user active status (Enable / Disable / Block).
    Requires Superadmin privileges.
    """
    user = await set_admin_user_status(
        db=db,
        user_id=user_id,
        is_active=status_data.is_active,
        current_admin_id=current_admin.id,
    )
    return AdminUserListItem(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        pic=user.pic,
        role=user.role,
        is_active=user.is_active,
        organization_id=user.organization_id,
        organization_name=None,
        is_org_owner=user.role.value == "org_owner",
        sessions_count=0,
        quizzes_count=0,
    )


@router.put("/{user_id}", response_model=AdminUserListItem)
@limiter.limit("30/minute")
async def update_user_profile_as_admin(
    request: Request,
    user_id: uuid.UUID,
    update_data: AdminUserUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Update user profile fields, role, or organization.
    Requires Superadmin privileges.
    """
    user = await update_admin_user(
        db=db,
        user_id=user_id,
        update_data=update_data,
        current_admin_id=current_admin.id,
    )
    return AdminUserListItem(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        pic=user.pic,
        role=user.role,
        is_active=user.is_active,
        organization_id=user.organization_id,
        organization_name=None,
        is_org_owner=user.role.value == "org_owner",
        sessions_count=0,
        quizzes_count=0,
    )


@router.delete("/{user_id}")
@limiter.limit("20/minute")
async def delete_user_as_admin(
    request: Request,
    user_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Permanently delete a user account from the system.
    Requires Superadmin privileges.
    """
    await delete_admin_user(
        db=db,
        user_id=user_id,
        current_admin_id=current_admin.id,
    )
    return {"message": "User deleted successfully", "id": str(user_id)}
