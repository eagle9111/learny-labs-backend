import uuid
from datetime import datetime, timezone
from typing import Optional
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_, desc, asc
from sqlalchemy.orm import selectinload

from app.models.organization import Organization
from app.models.user import User
from app.models.user_connector import UserConnector
from app.models.session import Session
from app.common.enums import Provider, OrgUserRole, AdminOrgStatusFilter
from app.shared.services.auth_service import get_password_hash
from app.shared.services.email_service import (
    send_organization_approval_email,
    send_organization_rejection_email,
)
from app.schemas.admin_organization_schema import (
    AdminOrgListItem,
    AdminOrgListResponse,
    AdminOrgDetailResponse,
    AdminOrgStudentItem,
    AdminOrgStudentUpdateRequest,
)
from app.shared.services.storage_cleanup_service import purge_user_storage_assets


async def list_admin_organizations(
    db: AsyncSession,
    search: Optional[str] = None,
    status_filter: AdminOrgStatusFilter = AdminOrgStatusFilter.ALL,
    page: int = 1,
    page_size: int = 12,
) -> AdminOrgListResponse:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    # Count active organizations globally
    active_count_res = await db.execute(
        select(func.count(Organization.id))
        .join(User, Organization.user_id == User.id)
        .filter(
            Organization.is_verified == True,
            Organization.is_rejected == False,
            User.is_active == True,
        )
    )
    active_count = active_count_res.scalar() or 0

    # Count not-activated organizations globally (pending, rejected, or disabled)
    not_activated_count_res = await db.execute(
        select(func.count(Organization.id))
        .join(User, Organization.user_id == User.id)
        .filter(
            or_(
                Organization.is_verified == False,
                Organization.is_rejected == True,
                User.is_active == False,
            )
        )
    )
    not_activated_count = not_activated_count_res.scalar() or 0

    # Base query joined with owner user
    query = (
        select(Organization)
        .join(User, Organization.user_id == User.id)
        .options(selectinload(Organization.user))
    )

    # Search filter
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Organization.org_name).like(term),
                func.lower(Organization.org_email_slug).like(term),
                func.lower(Organization.verification_email).like(term),
                func.lower(User.email).like(term),
                func.lower(User.full_name).like(term),
            )
        )

    # Status filter: Active vs Not Activated
    if status_filter == AdminOrgStatusFilter.ACTIVE:
        query = query.filter(
            Organization.is_verified == True,
            Organization.is_rejected == False,
            User.is_active == True,
        )
    elif status_filter == AdminOrgStatusFilter.NOT_ACTIVATED:
        query = query.filter(
            or_(
                Organization.is_verified == False,
                Organization.is_rejected == True,
                User.is_active == False,
            )
        )

    # Count total matching query
    count_query = select(func.count()).select_from(query.subquery())
    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    # Paginate and order
    query = query.order_by(desc(Organization.created_at)).offset(offset).limit(page_size)
    result = await db.execute(query)
    orgs = result.scalars().all()

    # Pre-fetch student counts for these organizations in a single query
    org_ids = [o.id for o in orgs]
    student_counts = {}
    if org_ids:
        sc_res = await db.execute(
            select(User.organization_id, func.count(User.id))
            .filter(
                User.organization_id.in_(org_ids),
                User.role == OrgUserRole.STUDENT,
            )
            .group_by(User.organization_id)
        )
        for org_id, count in sc_res.all():
            student_counts[org_id] = count

    items = []
    for org in orgs:
        owner = org.user
        is_active = bool(org.is_verified and not org.is_rejected and (owner.is_active if owner else False))
        items.append(
            AdminOrgListItem(
                id=org.id,
                user_id=org.user_id,
                org_name=org.org_name,
                org_email_slug=org.org_email_slug,
                verification_email=org.verification_email,
                logo_url=org.logo_url,
                website_url=org.website_url,
                is_verified=bool(org.is_verified) if org.is_verified is not None else False,
                is_rejected=bool(org.is_rejected) if org.is_rejected is not None else False,
                rejection_reason=org.rejection_reason,
                rejected_at=org.rejected_at,
                is_active=is_active,
                max_students=org.max_students,
                students_count=student_counts.get(org.id, 0),
                owner_name=owner.full_name if owner else None,
                owner_email=owner.email if owner else "",
                created_at=org.created_at,
            )
        )

    total_pages = max(1, (total + page_size - 1) // page_size)

    return AdminOrgListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        active_count=active_count,
        not_activated_count=not_activated_count,
        pending_count=not_activated_count,
        rejected_count=0,
    )


async def get_admin_organization_details(
    db: AsyncSession,
    org_id: uuid.UUID,
) -> AdminOrgDetailResponse:
    result = await db.execute(
        select(Organization)
        .options(selectinload(Organization.user))
        .filter(Organization.id == org_id)
    )
    org = result.scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    owner = org.user

    # Fetch all students in this organization
    students_res = await db.execute(
        select(User)
        .filter(
            User.organization_id == org.id,
            User.id != org.user_id,
        )
        .order_by(desc(User.is_active), asc(User.full_name))
    )
    students = students_res.scalars().all()
    student_ids = [s.id for s in students]

    # Pre-fetch session count & study minutes for all students
    session_stats = {}
    if student_ids:
        stats_res = await db.execute(
            select(
                Session.user_id,
                func.count(Session.id),
                func.coalesce(func.sum(Session.time_consumed_minutes), 0.0),
            )
            .filter(Session.user_id.in_(student_ids))
            .group_by(Session.user_id)
        )
        for uid, count, study_mins in stats_res.all():
            session_stats[uid] = (count, float(study_mins))

    student_items = []
    for s in students:
        s_count, s_mins = session_stats.get(s.id, (0, 0.0))
        student_items.append(
            AdminOrgStudentItem(
                id=s.id,
                full_name=s.full_name,
                email=s.email,
                is_active=s.is_active,
                sessions_count=s_count,
                total_study_minutes=round(s_mins, 1),
                created_at=None,
            )
        )

    return AdminOrgDetailResponse(
        id=org.id,
        user_id=org.user_id,
        org_name=org.org_name,
        org_email_slug=org.org_email_slug,
        verification_email=org.verification_email,
        logo_url=org.logo_url,
        website_url=org.website_url,
        is_verified=bool(org.is_verified) if org.is_verified is not None else False,
        is_rejected=bool(org.is_rejected) if org.is_rejected is not None else False,
        rejection_reason=org.rejection_reason,
        rejected_at=org.rejected_at,
        is_active=bool(org.is_verified and not org.is_rejected and (owner.is_active if owner else False)),
        max_students=org.max_students,
        students_count=len(student_items),
        owner_name=owner.full_name if owner else None,
        owner_email=owner.email if owner else "",
        created_at=org.created_at,
        students=student_items,
    )


async def toggle_admin_organization_status(
    db: AsyncSession,
    org_id: uuid.UUID,
    is_active: bool,
    current_admin_id: uuid.UUID,
) -> AdminOrgListItem:
    result = await db.execute(
        select(Organization)
        .options(selectinload(Organization.user))
        .filter(Organization.id == org_id)
    )
    org = result.scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    if org.user:
        org.user.is_active = is_active

    await db.commit()
    await db.refresh(org)
    if org.user:
        await db.refresh(org.user)

    # Get student count
    sc_res = await db.execute(
        select(func.count(User.id)).filter(
            User.organization_id == org.id,
            User.role == OrgUserRole.STUDENT,
        )
    )
    sc = sc_res.scalar() or 0

    return AdminOrgListItem(
        id=org.id,
        user_id=org.user_id,
        org_name=org.org_name,
        org_email_slug=org.org_email_slug,
        verification_email=org.verification_email,
        logo_url=org.logo_url,
        website_url=org.website_url,
        is_verified=bool(org.is_verified) if org.is_verified is not None else False,
        is_rejected=bool(org.is_rejected) if org.is_rejected is not None else False,
        rejection_reason=org.rejection_reason,
        rejected_at=org.rejected_at,
        is_active=org.user.is_active if org.user else is_active,
        max_students=org.max_students,
        students_count=sc,
        owner_name=org.user.full_name if org.user else None,
        owner_email=org.user.email if org.user else "",
        created_at=org.created_at,
    )


async def update_admin_organization_limit(
    db: AsyncSession,
    org_id: uuid.UUID,
    max_students: int,
    current_admin_id: uuid.UUID,
) -> AdminOrgListItem:
    result = await db.execute(
        select(Organization)
        .options(selectinload(Organization.user))
        .filter(Organization.id == org_id)
    )
    org = result.scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    org.max_students = max_students
    await db.commit()
    await db.refresh(org)

    # Get student count
    sc_res = await db.execute(
        select(func.count(User.id)).filter(
            User.organization_id == org.id,
            User.role == OrgUserRole.STUDENT,
        )
    )
    sc = sc_res.scalar() or 0

    return AdminOrgListItem(
        id=org.id,
        user_id=org.user_id,
        org_name=org.org_name,
        org_email_slug=org.org_email_slug,
        verification_email=org.verification_email,
        logo_url=org.logo_url,
        website_url=org.website_url,
        is_verified=bool(org.is_verified) if org.is_verified is not None else False,
        is_rejected=bool(org.is_rejected) if org.is_rejected is not None else False,
        rejection_reason=org.rejection_reason,
        rejected_at=org.rejected_at,
        is_active=org.user.is_active if org.user else True,
        max_students=org.max_students,
        students_count=sc,
        owner_name=org.user.full_name if org.user else None,
        owner_email=org.user.email if org.user else "",
        created_at=org.created_at,
    )


async def approve_admin_organization(
    db: AsyncSession,
    org_id: uuid.UUID,
    current_admin_id: uuid.UUID,
) -> AdminOrgListItem:
    result = await db.execute(
        select(Organization)
        .options(selectinload(Organization.user))
        .filter(Organization.id == org_id)
    )
    org = result.scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    org.is_verified = True
    org.is_rejected = False
    org.rejection_reason = None
    org.rejected_at = None
    if org.user:
        org.user.is_active = True

    await db.commit()
    await db.refresh(org)

    # Send approval email
    if org.user:
        await send_organization_approval_email(
            to_email=org.verification_email,
            org_name=org.org_name,
            login_email=org.user.email,
        )

    # Get student count
    sc_res = await db.execute(
        select(func.count(User.id)).filter(
            User.organization_id == org.id,
            User.role == OrgUserRole.STUDENT,
        )
    )
    sc = sc_res.scalar() or 0

    return AdminOrgListItem(
        id=org.id,
        user_id=org.user_id,
        org_name=org.org_name,
        org_email_slug=org.org_email_slug,
        verification_email=org.verification_email,
        logo_url=org.logo_url,
        website_url=org.website_url,
        is_verified=org.is_verified,
        is_rejected=org.is_rejected,
        rejection_reason=org.rejection_reason,
        rejected_at=org.rejected_at,
        is_active=org.user.is_active if org.user else True,
        max_students=org.max_students,
        students_count=sc,
        owner_name=org.user.full_name if org.user else None,
        owner_email=org.user.email if org.user else "",
        created_at=org.created_at,
    )


async def reject_admin_organization(
    db: AsyncSession,
    org_id: uuid.UUID,
    reason: Optional[str],
    current_admin_id: uuid.UUID,
) -> dict:
    result = await db.execute(
        select(Organization)
        .options(selectinload(Organization.user))
        .filter(Organization.id == org_id)
    )
    org = result.scalars().first()
    if not org:
        raise HTTPException(status_code=404, detail="Organization not found")

    verification_email = org.verification_email
    org_name = org.org_name
    owner_user = org.user

    # Mark as rejected rather than deleting so the admin can re-accept upon appeal
    org.is_rejected = True
    org.is_verified = False
    org.rejection_reason = reason
    org.rejected_at = datetime.now(timezone.utc)
    if owner_user:
        owner_user.is_active = False

    await db.commit()
    await db.refresh(org)

    # Send rejection email
    await send_organization_rejection_email(
        to_email=verification_email,
        org_name=org_name,
        reason=reason,
    )

    return {"message": f"Organization '{org_name}' rejected successfully", "id": str(org_id)}


async def update_admin_org_student(
    db: AsyncSession,
    org_id: uuid.UUID,
    student_id: uuid.UUID,
    update_data: AdminOrgStudentUpdateRequest,
    current_admin_id: uuid.UUID,
) -> AdminOrgStudentItem:
    result = await db.execute(
        select(User).filter(
            User.id == student_id,
            User.organization_id == org_id,
        )
    )
    student = result.scalars().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in this organization")

    if update_data.full_name is not None:
        student.full_name = update_data.full_name.strip()

    if update_data.is_active is not None:
        student.is_active = update_data.is_active

    await db.commit()
    await db.refresh(student)

    # Stats
    stats_res = await db.execute(
        select(
            func.count(Session.id),
            func.coalesce(func.sum(Session.time_consumed_minutes), 0.0),
        ).filter(Session.user_id == student.id)
    )
    count, study_mins = stats_res.first() or (0, 0.0)

    return AdminOrgStudentItem(
        id=student.id,
        full_name=student.full_name,
        email=student.email,
        is_active=student.is_active,
        sessions_count=count,
        total_study_minutes=round(float(study_mins), 1),
        created_at=None,
    )


async def delete_admin_org_student(
    db: AsyncSession,
    org_id: uuid.UUID,
    student_id: uuid.UUID,
    current_admin_id: uuid.UUID,
) -> dict:
    result = await db.execute(
        select(User).filter(
            User.id == student_id,
            User.organization_id == org_id,
        )
    )
    student = result.scalars().first()
    if not student:
        raise HTTPException(status_code=404, detail="Student not found in this organization")

    if student.role == OrgUserRole.ORG_OWNER:
        raise HTTPException(status_code=400, detail="Cannot delete organization owner through student action")

    # Purge student's documents and session images from Cloudflare R2 before DB cascade
    await purge_user_storage_assets(db, student_id, purge_org_logo=False)

    await db.delete(student)
    await db.commit()

    return {"message": "Student removed successfully", "id": str(student_id)}
