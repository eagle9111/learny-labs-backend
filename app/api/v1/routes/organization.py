import uuid
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.organization import Organization
from app.common.enums import OrgUserRole, OrgUserStatus
from app.core.rate_limiter import limiter
from app.schemas.org_schema import (
    CreateOrgUserRequest,
    UpdateOrgUserRequest,
    ToggleUserStatusRequest,
    OrgUserResponse,
    OrgUsersListResponse,
    OrgAnalyticsOverviewResponse,
    StudentDetailAnalyticsResponse,
    PublicInstitutionItem,
    PublicInstitutionsResponse,
)
from app.schemas.notification_schema import (
    OrgLimitIncreaseRequest,
    OrgNotificationListItem,
    OrgNotificationListResponse,
)
from app.shared.services.organization_service import (
    list_org_users,
    create_org_user,
    update_org_user,
    toggle_org_user_status,
    delete_org_user,
    get_org_analytics_overview,
    get_student_detail_analytics,
)
from app.shared.services.notification_service import (
    create_org_limit_request,
    get_org_notifications,
)

router = APIRouter(prefix="/organization", tags=["Organization Management"])


@router.get("/public/active", response_model=PublicInstitutionsResponse)
@limiter.limit("120/minute")
async def get_public_active_organizations_endpoint(
    request: Request,
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(50, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
):
    """
    Public endpoint for landing page to display verified partner institutions with live student counts and pagination.
    """
    # Count total verified active organizations
    total_res = await db.execute(
        select(func.count(Organization.id)).filter(
            Organization.is_verified == True, Organization.is_rejected == False
        )
    )
    total_count = total_res.scalar() or 0
    total_pages = max(1, (total_count + page_size - 1) // page_size)

    offset = (page - 1) * page_size
    result = await db.execute(
        select(Organization)
        .filter(Organization.is_verified == True, Organization.is_rejected == False)
        .order_by(Organization.created_at.desc())
        .offset(offset)
        .limit(page_size)
    )
    orgs = result.scalars().all()
    
    institutions = []
    for org in orgs:
        count_res = await db.execute(
            select(func.count(User.id)).filter(User.organization_id == org.id)
        )
        students_count = count_res.scalar() or 0

        institutions.append(
            PublicInstitutionItem(
                id=org.id,
                name=org.org_name,
                slug=org.org_email_slug,
                logo_url=org.logo_url,
                website_url=org.website_url,
                students_count=students_count,
                created_at=org.created_at,
            )
        )
    return PublicInstitutionsResponse(
        institutions=institutions,
        total=total_count,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )



async def get_current_org(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Organization:
    # Look for organization owned by this user
    result = await db.execute(
        select(Organization).filter(Organization.user_id == current_user.id)
    )
    org = result.scalars().first()

    if not org and current_user.organization_id:
        result = await db.execute(
            select(Organization).filter(Organization.id == current_user.organization_id)
        )
        org = result.scalars().first()

    if not org or (org.user_id != current_user.id and current_user.role != OrgUserRole.ORG_OWNER):
        raise HTTPException(
            status_code=403,
            detail="Access forbidden: You must be an organization administrator to access this resource."
        )

    return org


@router.get("/users", response_model=OrgUsersListResponse)
@limiter.limit("60/minute")
async def get_users_endpoint(
    request: Request,
    search: str | None = Query(None, description="Search by name or email"),
    status: OrgUserStatus | None = Query(None, description="Filter by status"),
    role: OrgUserRole | None = Query(None, description="Filter by role"),
    page: int = Query(1, ge=1),
    limit: int = Query(50, ge=1, le=100),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await list_org_users(org, db, search=search, status=status, role=role, page=page, limit=limit)


@router.post("/users", response_model=OrgUserResponse)
@limiter.limit("20/minute")
async def create_user_endpoint(
    request: Request,
    payload: CreateOrgUserRequest,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await create_org_user(org, payload, db)


@router.put("/users/{user_id}", response_model=OrgUserResponse)
@limiter.limit("30/minute")
async def update_user_endpoint(
    request: Request,
    user_id: uuid.UUID,
    payload: UpdateOrgUserRequest,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await update_org_user(org, user_id, payload, db)


@router.patch("/users/{user_id}/status", response_model=OrgUserResponse)
@limiter.limit("30/minute")
async def toggle_user_status_endpoint(
    request: Request,
    user_id: uuid.UUID,
    payload: ToggleUserStatusRequest,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await toggle_org_user_status(org, user_id, payload.is_active, db)


@router.delete("/users/{user_id}")
@limiter.limit("20/minute")
async def delete_user_endpoint(
    request: Request,
    user_id: uuid.UUID,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await delete_org_user(org, user_id, db)


@router.get("/analytics/overview", response_model=OrgAnalyticsOverviewResponse)
@limiter.limit("60/minute")
async def get_analytics_overview_endpoint(
    request: Request,
    timeframe_days: int = Query(30, ge=7, le=90),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await get_org_analytics_overview(org, db, timeframe_days=timeframe_days)


@router.get("/analytics/students/{student_id}", response_model=StudentDetailAnalyticsResponse)
@limiter.limit("60/minute")
async def get_student_analytics_endpoint(
    request: Request,
    student_id: uuid.UUID,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    return await get_student_detail_analytics(org, student_id, db)


@router.post("/limit-request", response_model=OrgNotificationListItem)
@limiter.limit("10/minute")
async def request_limit_increase_endpoint(
    request: Request,
    body: OrgLimitIncreaseRequest,
    current_user: User = Depends(get_current_user),
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    """
    Organization requests a higher student capacity limit with justification text.
    """
    notification = await create_org_limit_request(
        db=db,
        org=org,
        user=current_user,
        requested_limit=body.requested_limit,
        message=body.message,
    )
    return OrgNotificationListItem(
        id=notification.id,
        type=notification.type,
        status=notification.status,
        title=notification.title,
        message=notification.message,
        data=notification.data,
        admin_reply=notification.admin_reply,
        replied_at=notification.replied_at,
        created_at=notification.created_at,
    )


@router.get("/notifications", response_model=OrgNotificationListResponse)
@limiter.limit("60/minute")
async def get_org_notifications_endpoint(
    request: Request,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
):
    """
    List all notifications and admin replies for this organization.
    """
    return await get_org_notifications(db=db, org_id=org.id)

