from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_
from app.models.user import User
from app.models.organization import Organization
from app.models.session import Session
from app.models.quiz import QuizQuestion
from app.models.app_review import AppReview
from app.common.enums import OrgUserRole
from app.schemas.admin_kpi_schema import AdminKPIOverviewResponse


async def get_admin_kpis_overview(db: AsyncSession) -> AdminKPIOverviewResponse:
    """
    Computes system-wide KPIs for the Admin Overview dashboard:
    - Total non-admin users
    - Total active (verified & active owner) organizations
    - Total blocked (deactivated or unverified) organizations
    - Total blocked standalone personal students
    - Total tutoring sessions created
    - Total multiple-choice questions generated
    - Average user review rating out of 5 and total reviews count
    """

    # 1. Total registered users (excluding super admin accounts)
    users_query = select(func.count(User.id)).filter(User.role != OrgUserRole.SUPER_ADMIN)
    users_res = await db.execute(users_query)
    total_users = users_res.scalar() or 0

    # 2. Total active organizations (verified + active owner)
    active_orgs_query = (
        select(func.count(Organization.id))
        .join(User, Organization.user_id == User.id)
        .filter(User.is_active == True, Organization.is_verified == True)
    )
    active_orgs_res = await db.execute(active_orgs_query)
    total_active_organizations = active_orgs_res.scalar() or 0

    # 3. Total blocked/inactive organizations (unverified or deactivated owner)
    blocked_orgs_query = (
        select(func.count(Organization.id))
        .join(User, Organization.user_id == User.id)
        .filter(or_(User.is_active == False, Organization.is_verified == False))
    )
    blocked_orgs_res = await db.execute(blocked_orgs_query)
    total_blocked_organizations = blocked_orgs_res.scalar() or 0

    # 4. Total blocked personal users (standalone students without organization and deactivated)
    blocked_personal_query = select(func.count(User.id)).filter(
        User.is_active == False,
        User.organization_id.is_(None),
        User.role == OrgUserRole.STUDENT
    )
    blocked_personal_res = await db.execute(blocked_personal_query)
    total_blocked_personal_users = blocked_personal_res.scalar() or 0

    # 5. Total sessions
    sessions_query = select(func.count(Session.id))
    sessions_res = await db.execute(sessions_query)
    total_sessions = sessions_res.scalar() or 0

    # 6. Total MCQ questions generated
    mcqs_query = select(func.count(QuizQuestion.id))
    mcqs_res = await db.execute(mcqs_query)
    total_mcq_generated = mcqs_res.scalar() or 0

    # 7. Total average user rating and count of reviews
    rates_query = select(
        func.coalesce(func.avg(AppReview.rating), 0.0),
        func.count(AppReview.id)
    )
    rates_res = await db.execute(rates_query)
    avg_rate, total_reviews = rates_res.one()
    average_user_rating = round(float(avg_rate), 2)
    total_reviews_count = int(total_reviews)

    return AdminKPIOverviewResponse(
        total_users=total_users,
        total_active_organizations=total_active_organizations,
        total_blocked_organizations=total_blocked_organizations,
        total_blocked_personal_users=total_blocked_personal_users,
        total_sessions=total_sessions,
        total_mcq_generated=total_mcq_generated,
        average_user_rating=average_user_rating,
        total_reviews_count=total_reviews_count,
    )
