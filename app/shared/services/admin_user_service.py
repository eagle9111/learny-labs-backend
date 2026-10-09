import uuid
import logging
from typing import Optional

logger = logging.getLogger(__name__)
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_, desc, asc
from sqlalchemy.orm import selectinload
from fastapi import HTTPException
from app.models.user import User
from app.models.organization import Organization
from app.models.session import Session
from app.models.quiz import ProjectQuiz
from app.models.project import Project
from app.models.user_connector import UserConnector
from app.models.user_daily_token_usage import UserDailyTokenUsage
from app.models.user_learning_profile import UserLearningProfile
from app.models.user_persona_profile import UserPersonaProfile
from app.common.enums import OrgUserRole, AdminUserStatusFilter, AdminUserAccountTypeFilter, Provider
from app.shared.services.auth_service import get_password_hash, check_global_user_limit
from app.schemas.admin_user_schema import (
    AdminUserListItem,
    AdminUserListResponse,
    AdminUserDetailsResponse,
    AdminUserUpdateRequest,
    AdminUserCreateRequest,
)
from app.shared.services.storage_cleanup_service import purge_user_storage_assets


async def list_admin_users(
    db: AsyncSession,
    search: Optional[str] = None,
    status_filter: AdminUserStatusFilter = AdminUserStatusFilter.ALL,
    account_type_filter: AdminUserAccountTypeFilter = AdminUserAccountTypeFilter.ALL,
    page: int = 1,
    page_size: int = 10,
) -> AdminUserListResponse:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    # Base query: strictly personal accounts (standalone, not affiliated with any organization and not admin)
    query = select(User).options(
        selectinload(User.organization),
        selectinload(User.member_of_organization),
        selectinload(User.connectors),
    ).filter(
        User.role == OrgUserRole.STUDENT,
        User.organization_id.is_(None)
    )

    # Search filter
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(User.email).like(term),
                func.lower(User.full_name).like(term)
            )
        )

    # Status filter
    if status_filter == AdminUserStatusFilter.ACTIVE:
        query = query.filter(User.is_active == True)
    elif status_filter == AdminUserStatusFilter.BLOCKED:
        query = query.filter(User.is_active == False)

    # Count total matching users
    count_query = select(func.count()).select_from(query.subquery())
    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    # Paginate and order
    query = query.order_by(desc(User.is_active), asc(User.email)).offset(offset).limit(page_size)
    result = await db.execute(query)
    users = result.scalars().all()

    # Pre-fetch counts and tokens for these users in single queries
    user_ids = [u.id for u in users]
    sessions_counts = {}
    quizzes_counts = {}
    daily_tokens_counts = {}
    total_tokens_counts = {}

    if user_ids:
        s_res = await db.execute(
            select(Session.user_id, func.count(Session.id))
            .filter(Session.user_id.in_(user_ids))
            .group_by(Session.user_id)
        )
        for uid, count in s_res.all():
            sessions_counts[uid] = count

        q_res = await db.execute(
            select(ProjectQuiz.user_id, func.count(ProjectQuiz.id))
            .filter(ProjectQuiz.user_id.in_(user_ids))
            .group_by(ProjectQuiz.user_id)
        )
        for uid, count in q_res.all():
            quizzes_counts[uid] = count

        today = func.current_date()
        today_res = await db.execute(
            select(UserDailyTokenUsage.user_id, func.coalesce(func.sum(UserDailyTokenUsage.used_tokens), 0))
            .filter(UserDailyTokenUsage.user_id.in_(user_ids), UserDailyTokenUsage.date == today)
            .group_by(UserDailyTokenUsage.user_id)
        )
        for uid, tok in today_res.all():
            daily_tokens_counts[uid] = int(tok or 0)

        usage_res = await db.execute(
            select(UserDailyTokenUsage.user_id, func.coalesce(func.sum(UserDailyTokenUsage.used_tokens), 0))
            .filter(UserDailyTokenUsage.user_id.in_(user_ids))
            .group_by(UserDailyTokenUsage.user_id)
        )
        usage_map = {uid: int(tok or 0) for uid, tok in usage_res.all()}

        sess_tok_res = await db.execute(
            select(Session.user_id, func.coalesce(func.sum(Session.input_tokens + Session.output_tokens), 0))
            .filter(Session.user_id.in_(user_ids))
            .group_by(Session.user_id)
        )
        sess_tok_map = {uid: int(tok or 0) for uid, tok in sess_tok_res.all()}

        for uid in user_ids:
            total_tokens_counts[uid] = max(usage_map.get(uid, 0), sess_tok_map.get(uid, 0))

    items = []
    for u in users:
        is_org_owner = u.role == OrgUserRole.ORG_OWNER
        owned_org_name = u.organization.org_name if u.organization else None
        org_name = u.member_of_organization.org_name if u.member_of_organization else owned_org_name

        items.append(
            AdminUserListItem(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                pic=u.pic,
                role=u.role,
                is_active=u.is_active,
                organization_id=u.organization_id,
                organization_name=org_name,
                is_org_owner=is_org_owner,
                owned_organization_name=owned_org_name,
                sessions_count=sessions_counts.get(u.id, 0),
                quizzes_count=quizzes_counts.get(u.id, 0),
                daily_tokens_consumed_today=daily_tokens_counts.get(u.id, 0),
                total_tokens_consumed=total_tokens_counts.get(u.id, 0),
            )
        )

    total_pages = max(1, (total + page_size - 1) // page_size)

    return AdminUserListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


async def get_admin_user_details(db: AsyncSession, user_id: uuid.UUID) -> AdminUserDetailsResponse:
    result = await db.execute(
        select(User)
        .options(
            selectinload(User.organization),
            selectinload(User.member_of_organization),
            selectinload(User.learning_profile),
            selectinload(User.user_persona_profile),
            selectinload(User.connectors),
        )
        .filter(User.id == user_id)
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Counts
    sessions_res = await db.execute(
        select(func.count(Session.id)).filter(Session.user_id == user_id)
    )
    sessions_count = sessions_res.scalar() or 0

    projects_res = await db.execute(
        select(func.count(Project.id)).filter(Project.user_id == user_id)
    )
    projects_count = projects_res.scalar() or 0

    quizzes_res = await db.execute(
        select(func.count(ProjectQuiz.id)).filter(ProjectQuiz.user_id == user_id)
    )
    quizzes_count = quizzes_res.scalar() or 0

    # Daily tokens
    today = func.current_date()
    tokens_res = await db.execute(
        select(UserDailyTokenUsage.used_tokens).filter(
            UserDailyTokenUsage.user_id == user_id,
            UserDailyTokenUsage.date == today
        )
    )
    daily_tokens = tokens_res.scalar() or 0

    # Total lifetime tokens
    tokens_total_res = await db.execute(
        select(func.coalesce(func.sum(UserDailyTokenUsage.used_tokens), 0)).filter(
            UserDailyTokenUsage.user_id == user_id
        )
    )
    total_tokens_usage = tokens_total_res.scalar() or 0

    session_tokens_res = await db.execute(
        select(func.coalesce(func.sum(Session.input_tokens + Session.output_tokens), 0)).filter(
            Session.user_id == user_id
        )
    )
    total_session_tokens = session_tokens_res.scalar() or 0

    total_tokens_consumed = max(int(total_tokens_usage), int(total_session_tokens))

    is_org_owner = user.role == OrgUserRole.ORG_OWNER
    owned_org_id = user.organization.id if user.organization else None
    owned_org_name = user.organization.org_name if user.organization else None
    owned_org_verified = user.organization.is_verified if user.organization else None
    org_name = user.member_of_organization.org_name if user.member_of_organization else owned_org_name

    providers = [c.provider.value if hasattr(c.provider, "value") else str(c.provider) for c in (user.connectors or [])]

    learning_style = None
    if user.learning_profile and getattr(user.learning_profile, "learning_style", None):
        ls = user.learning_profile.learning_style
        learning_style = ls.value if hasattr(ls, "value") else str(ls)

    preferred_pace = None
    if user.learning_profile and getattr(user.learning_profile, "preferred_pace", None):
        pp = user.learning_profile.preferred_pace
        preferred_pace = pp.value if hasattr(pp, "value") else str(pp)

    teaching_approach = None
    if user.user_persona_profile and getattr(user.user_persona_profile, "communication_style", None):
        cs = user.user_persona_profile.communication_style
        teaching_approach = cs.value if hasattr(cs, "value") else str(cs)

    return AdminUserDetailsResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        pic=user.pic,
        role=user.role,
        is_active=user.is_active,
        organization_id=user.organization_id,
        organization_name=org_name,
        is_org_owner=is_org_owner,
        owned_organization_id=owned_org_id,
        owned_organization_name=owned_org_name,
        owned_organization_verified=owned_org_verified,
        sessions_count=sessions_count,
        projects_count=projects_count,
        quizzes_count=quizzes_count,
        daily_tokens_consumed_today=daily_tokens,
        total_tokens_consumed=total_tokens_consumed,
        learning_style=learning_style,
        preferred_pace=preferred_pace,
        teaching_approach=teaching_approach,
        providers=providers,
    )


async def set_admin_user_status(
    db: AsyncSession,
    user_id: uuid.UUID,
    is_active: bool,
    current_admin_id: uuid.UUID
) -> User:
    result = await db.execute(select(User).filter(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    # Safety: Cannot deactivate self
    if user_id == current_admin_id and not is_active:
        raise HTTPException(status_code=400, detail="Cannot deactivate your own administrator account")

    user.is_active = is_active
    await db.commit()
    await db.refresh(user)
    return user


async def update_admin_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    update_data: AdminUserUpdateRequest,
    current_admin_id: uuid.UUID
) -> User:
    result = await db.execute(select(User).filter(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if update_data.full_name is not None:
        user.full_name = update_data.full_name

    if update_data.is_active is not None:
        if user_id == current_admin_id and not update_data.is_active:
            raise HTTPException(status_code=400, detail="Cannot deactivate your own administrator account")
        user.is_active = update_data.is_active

    if update_data.role is not None:
        if user_id == current_admin_id and update_data.role != OrgUserRole.SUPER_ADMIN:
            raise HTTPException(status_code=400, detail="Cannot revoke your own superadmin privileges")
        user.role = update_data.role

    if update_data.organization_id is not None:
        user.organization_id = update_data.organization_id

    await db.commit()
    await db.refresh(user)
    return user


async def delete_admin_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    current_admin_id: uuid.UUID
) -> None:
    result = await db.execute(select(User).filter(User.id == user_id))
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")

    if user_id == current_admin_id:
        raise HTTPException(status_code=400, detail="Cannot delete your own administrator account")

    # Purge user documents and session images from Cloudflare R2 before DB cascade
    await purge_user_storage_assets(db, user_id)

    # Clean up associated app reviews
    try:
        from app.models.app_review import AppReview
        from sqlalchemy import delete as sa_delete
        await db.execute(sa_delete(AppReview).filter(AppReview.user_id == user_id))
    except Exception as e:
        logger.warning(f"[delete_admin_user] Error deleting user app reviews: {e}")

    await db.delete(user)
    await db.commit()


async def create_admin_user(
    db: AsyncSession,
    create_data: AdminUserCreateRequest
) -> User:
    normalized_email = create_data.email.strip().lower()

    # Check for existing email
    existing_res = await db.execute(select(User).filter(User.email == normalized_email))
    if existing_res.scalars().first():
        raise HTTPException(status_code=400, detail="Email is already registered")

    # Enforce platform-wide user limit
    await check_global_user_limit(db)

    new_user = User(
        email=normalized_email,
        full_name=create_data.full_name,
        role=create_data.role,
        organization_id=create_data.organization_id,
        is_active=create_data.is_active,
    )
    db.add(new_user)
    await db.flush()

    # Add password connector
    hashed = get_password_hash(create_data.password)
    connector = UserConnector(
        user_id=new_user.id,
        provider=Provider.JWT,
        provider_id=normalized_email,
        password_hash=hashed,
    )
    db.add(connector)
    await db.commit()
    await db.refresh(new_user)
    return new_user
