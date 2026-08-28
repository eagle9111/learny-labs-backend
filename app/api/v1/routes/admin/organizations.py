import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Request, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_admin_user
from app.models.user import User
from app.common.enums import AdminOrgStatusFilter
from app.schemas.admin_organization_schema import (
    AdminOrgListResponse,
    AdminOrgDetailResponse,
    AdminOrgListItem,
    AdminOrgStudentItem,
    AdminOrgStatusUpdateRequest,
    AdminOrgLimitUpdateRequest,
    AdminOrgRejectRequest,
    AdminOrgStudentUpdateRequest,
)
from app.shared.services.admin_organization_service import (
    list_admin_organizations,
    get_admin_organization_details,
    toggle_admin_organization_status,
    update_admin_organization_limit,
    approve_admin_organization,
    reject_admin_organization,
    update_admin_org_student,
    delete_admin_org_student,
)
from app.core.rate_limiter import limiter

router = APIRouter()


@router.get("", response_model=AdminOrgListResponse)
@limiter.limit("60/minute")
async def get_admin_organizations(
    request: Request,
    search: Optional[str] = Query(None, description="Search term for name, slug, or email"),
    status: AdminOrgStatusFilter = Query(AdminOrgStatusFilter.ALL, description="Filter by status (all/active/not_activated)"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(12, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    List organizations with search, status filters, and pagination.
    Requires Superadmin privileges.
    """
    return await list_admin_organizations(
        db=db,
        search=search,
        status_filter=status,
        page=page,
        page_size=page_size,
    )


@router.get("/{org_id}", response_model=AdminOrgDetailResponse)
@limiter.limit("60/minute")
async def get_admin_organization_by_id(
    request: Request,
    org_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Get detailed organization profile and student roster.
    Requires Superadmin privileges.
    """
    return await get_admin_organization_details(db=db, org_id=org_id)


@router.patch("/{org_id}/status", response_model=AdminOrgListItem)
@limiter.limit("60/minute")
async def toggle_organization_status(
    request: Request,
    org_id: uuid.UUID,
    status_data: AdminOrgStatusUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Toggle organization active status (Enable / Disable).
    Requires Superadmin privileges.
    """
    return await toggle_admin_organization_status(
        db=db,
        org_id=org_id,
        is_active=status_data.is_active,
        current_admin_id=current_admin.id,
    )


@router.patch("/{org_id}/limit", response_model=AdminOrgListItem)
@limiter.limit("60/minute")
async def update_organization_student_limit(
    request: Request,
    org_id: uuid.UUID,
    limit_data: AdminOrgLimitUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Update max student limit for an organization.
    Requires Superadmin privileges.
    """
    return await update_admin_organization_limit(
        db=db,
        org_id=org_id,
        max_students=limit_data.max_students,
        current_admin_id=current_admin.id,
    )


@router.post("/{org_id}/approve", response_model=AdminOrgListItem)
@limiter.limit("30/minute")
async def approve_organization(
    request: Request,
    org_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Approve a newly registered organization and dispatch approval confirmation email.
    Requires Superadmin privileges.
    """
    return await approve_admin_organization(
        db=db,
        org_id=org_id,
        current_admin_id=current_admin.id,
    )


@router.post("/{org_id}/reject")
@limiter.limit("30/minute")
async def reject_organization(
    request: Request,
    org_id: uuid.UUID,
    reject_data: AdminOrgRejectRequest = AdminOrgRejectRequest(),
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Reject a newly registered organization and dispatch explanation email.
    Requires Superadmin privileges.
    """
    return await reject_admin_organization(
        db=db,
        org_id=org_id,
        reason=reject_data.reason,
        current_admin_id=current_admin.id,
    )


@router.put("/{org_id}/students/{student_id}", response_model=AdminOrgStudentItem)
@limiter.limit("60/minute")
async def update_organization_student(
    request: Request,
    org_id: uuid.UUID,
    student_id: uuid.UUID,
    update_data: AdminOrgStudentUpdateRequest,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Edit student details (name, active status, password) under an organization.
    Requires Superadmin privileges.
    """
    return await update_admin_org_student(
        db=db,
        org_id=org_id,
        student_id=student_id,
        update_data=update_data,
        current_admin_id=current_admin.id,
    )


@router.delete("/{org_id}/students/{student_id}")
@limiter.limit("30/minute")
async def delete_organization_student(
    request: Request,
    org_id: uuid.UUID,
    student_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    current_admin: User = Depends(get_current_admin_user),
):
    """
    Delete a student from an organization.
    Requires Superadmin privileges.
    """
    return await delete_admin_org_student(
        db=db,
        org_id=org_id,
        student_id=student_id,
        current_admin_id=current_admin.id,
    )
