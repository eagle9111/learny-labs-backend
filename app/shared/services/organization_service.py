import uuid
from datetime import datetime, timedelta, timezone
from collections import Counter
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, update, delete, desc
from sqlalchemy.orm import selectinload

from app.models.organization import Organization
from app.models.user import User
from app.models.user_connector import UserConnector
from app.models.session import Session
from app.models.session_report import SessionReport
from app.models.project import Project
from app.models.quiz import ProjectQuiz
from app.models.user_learning_profile import UserLearningProfile
from app.models.user_persona_profile import UserPersonaProfile
from app.common.enums import Provider, OrgUserRole, OrgUserStatus
from app.shared.services.auth_service import get_password_hash, check_global_user_limit
from app.schemas.org_schema import (
    CreateOrgUserRequest,
    UpdateOrgUserRequest,
    OrgUserResponse,
    OrgUsersListResponse,
    ActivityTrendItem,
    TopicMetricItem,
    OrgAnalyticsOverviewResponse,
    SessionHistoryItem,
    StudentDetailAnalyticsResponse,
)


def _format_student_email(username: str, org_email_slug: str) -> str:
    cleaned_username = username.strip().lower()
    return f"{cleaned_username}+{org_email_slug}@learny-labs.com"


async def list_org_users(
    org: Organization,
    db: AsyncSession,
    search: str | None = None,
    status: OrgUserStatus | None = None,
    role: OrgUserRole | None = None,
    page: int = 1,
    limit: int = 50,
) -> OrgUsersListResponse:
    # Base query for all members in the organization (excluding the owner)
    query = select(User).filter(
        User.organization_id == org.id,
        User.id != org.user_id
    )

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter((User.full_name.ilike(term)) | (User.email.ilike(term)))

    if status == OrgUserStatus.ACTIVE:
        query = query.filter(User.is_active == True)
    elif status == OrgUserStatus.DISABLED:
        query = query.filter(User.is_active == False)

    if role:
        query = query.filter(User.role == role)

    # Calculate overall active and disabled counts for this organization
    active_count_res = await db.execute(
        select(func.count(User.id)).filter(
            User.organization_id == org.id,
            User.id != org.user_id,
            User.is_active == True
        )
    )
    active_count = active_count_res.scalar() or 0

    disabled_count_res = await db.execute(
        select(func.count(User.id)).filter(
            User.organization_id == org.id,
            User.id != org.user_id,
            User.is_active == False
        )
    )
    disabled_count = disabled_count_res.scalar() or 0
    total_students_count = active_count + disabled_count

    # Execute filtered query with order
    query = query.order_by(User.is_active.desc(), desc(User.id)).offset((page - 1) * limit).limit(limit)
    result = await db.execute(query)
    users = result.scalars().all()

    # Enrich users with session counts and study time
    user_responses: list[OrgUserResponse] = []
    for u in users:
        # Get total sessions count and total study minutes
        stats_res = await db.execute(
            select(
                func.count(Session.id),
                func.coalesce(func.sum(Session.time_consumed_minutes), 0.0)
            ).filter(Session.user_id == u.id)
        )
        sessions_count, study_mins = stats_res.first() or (0, 0.0)

        # Get projects count
        proj_res = await db.execute(
            select(func.count(Project.id)).filter(Project.user_id == u.id)
        )
        proj_count = proj_res.scalar() or 0

        user_responses.append(
            OrgUserResponse(
                id=u.id,
                email=u.email,
                full_name=u.full_name,
                pic=u.pic,
                is_active=u.is_active,
                role=u.role,
                password=u.initial_password,
                total_sessions=sessions_count,
                total_study_minutes=round(float(study_mins), 1),
                projects_count=proj_count,
                created_at=None,
            )
        )

    return OrgUsersListResponse(
        users=user_responses,
        total_count=len(user_responses),
        active_count=active_count,
        disabled_count=disabled_count,
        max_students=org.max_students,
        current_students_count=total_students_count,
    )


async def create_org_user(
    org: Organization,
    data: CreateOrgUserRequest,
    db: AsyncSession,
) -> OrgUserResponse:
    # 1. Check student limit capacity
    current_count_res = await db.execute(
        select(func.count(User.id)).filter(
            User.organization_id == org.id,
            User.id != org.user_id
        )
    )
    current_count = current_count_res.scalar() or 0

    if current_count >= org.max_students:
        raise HTTPException(
            status_code=400,
            detail=f"Organization student limit reached (max: {org.max_students}). Please contact support or upgrade your plan to add more students."
        )

    # 2. Construct student email
    student_email = _format_student_email(data.username, org.org_email_slug)

    # 3. Check if email already exists globally in users or organizations
    existing_user_res = await db.execute(select(User).filter(User.email == student_email))
    if existing_user_res.scalars().first():
        raise HTTPException(
            status_code=400,
            detail=f"A user with email '{student_email}' already exists in the system."
        )

    existing_org_res = await db.execute(select(Organization).filter(Organization.verification_email == student_email))
    if existing_org_res.scalars().first():
        raise HTTPException(
            status_code=400,
            detail=f"The email '{student_email}' is already registered as an organization email."
        )

    # 4. Enforce platform-wide user limit
    await check_global_user_limit(db)

    # 5. Create User entity
    new_user = User(
        email=student_email,
        full_name=data.full_name.strip(),
        organization_id=org.id,
        role=data.role,
        is_active=True,
        initial_password=data.password,
    )
    db.add(new_user)
    await db.commit()
    await db.refresh(new_user)

    # 5. Create JWT connector with hashed password
    connector = UserConnector(
        user_id=new_user.id,
        provider=Provider.JWT,
        provider_id=student_email,
        password_hash=get_password_hash(data.password),
    )
    db.add(connector)
    await db.commit()

    return OrgUserResponse(
        id=new_user.id,
        email=new_user.email,
        full_name=new_user.full_name,
        pic=new_user.pic,
        is_active=new_user.is_active,
        role=new_user.role,
        password=new_user.initial_password,
        total_sessions=0,
        total_study_minutes=0.0,
        projects_count=0,
        created_at=None,
    )


async def get_org_user(
    org: Organization,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> User:
    result = await db.execute(
        select(User).filter(
            User.id == user_id,
            User.organization_id == org.id,
            User.id != org.user_id
        )
    )
    user = result.scalars().first()
    if not user:
        raise HTTPException(status_code=404, detail="Student / User not found in this organization.")
    return user


async def update_org_user(
    org: Organization,
    user_id: uuid.UUID,
    data: UpdateOrgUserRequest,
    db: AsyncSession,
) -> OrgUserResponse:
    user = await get_org_user(org, user_id, db)

    if data.full_name is not None and data.full_name.strip():
        user.full_name = data.full_name.strip()

    if data.role is not None:
        user.role = data.role

    if data.password is not None and data.password.strip():
        user.initial_password = data.password.strip()
        connector_res = await db.execute(
            select(UserConnector).filter(
                UserConnector.user_id == user.id,
                UserConnector.provider == Provider.JWT
            )
        )
        connector = connector_res.scalars().first()
        if connector:
            connector.password_hash = get_password_hash(data.password.strip())
        else:
            new_conn = UserConnector(
                user_id=user.id,
                provider=Provider.JWT,
                provider_id=user.email,
                password_hash=get_password_hash(data.password.strip()),
            )
            db.add(new_conn)

    await db.commit()
    await db.refresh(user)

    # Fetch stats
    stats_res = await db.execute(
        select(
            func.count(Session.id),
            func.coalesce(func.sum(Session.time_consumed_minutes), 0.0)
        ).filter(Session.user_id == user.id)
    )
    sessions_count, study_mins = stats_res.first() or (0, 0.0)

    proj_res = await db.execute(
        select(func.count(Project.id)).filter(Project.user_id == user.id)
    )
    proj_count = proj_res.scalar() or 0

    return OrgUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        pic=user.pic,
        is_active=user.is_active,
        role=user.role,
        password=user.initial_password,
        total_sessions=sessions_count,
        total_study_minutes=round(float(study_mins), 1),
        projects_count=proj_count,
    )


async def toggle_org_user_status(
    org: Organization,
    user_id: uuid.UUID,
    is_active: bool,
    db: AsyncSession,
) -> OrgUserResponse:
    user = await get_org_user(org, user_id, db)
    user.is_active = is_active
    await db.commit()
    await db.refresh(user)

    return OrgUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        pic=user.pic,
        is_active=user.is_active,
        role=user.role,
    )


async def delete_org_user(
    org: Organization,
    user_id: uuid.UUID,
    db: AsyncSession,
) -> dict:
    user = await get_org_user(org, user_id, db)
    await db.delete(user)
    await db.commit()
    return {"message": f"User {user.email} deleted successfully"}


async def get_org_analytics_overview(
    org: Organization,
    db: AsyncSession,
    timeframe_days: int = 30,
) -> OrgAnalyticsOverviewResponse:
    # 1. Total & active students
    students_res = await db.execute(
        select(User).filter(
            User.organization_id == org.id,
            User.id != org.user_id
        )
    )
    students = students_res.scalars().all()
    student_ids = [s.id for s in students]

    total_students = len(students)
    active_students = sum(1 for s in students if s.is_active)
    disabled_students = total_students - active_students

    if not student_ids:
        return OrgAnalyticsOverviewResponse(
            total_students=0,
            active_students=0,
            disabled_students=0,
            max_students=org.max_students,
            total_sessions=0,
            total_study_hours=0.0,
            average_quiz_accuracy=0.0,
            total_quizzes_taken=0,
            activity_trends=[],
            top_mastered_topics=[],
            topics_needing_review=[],
        )

    # 2. Total Sessions and Total Study Hours across all students
    sessions_stats_res = await db.execute(
        select(
            func.count(Session.id),
            func.coalesce(func.sum(Session.time_consumed_minutes), 0.0)
        ).filter(Session.user_id.in_(student_ids))
    )
    total_sessions, total_study_mins = sessions_stats_res.first() or (0, 0.0)
    total_study_hours = round(float(total_study_mins) / 60.0, 1)

    # 3. Quiz Accuracy and Topic Masteries from Session Reports
    reports_res = await db.execute(
        select(SessionReport).join(Session, SessionReport.session_id == Session.id)
        .filter(Session.user_id.in_(student_ids))
    )
    reports = reports_res.scalars().all()

    total_quiz_q = 0
    total_quiz_correct = 0
    total_quizzes_taken = 0
    mastered_topics_counter = Counter()
    review_topics_counter = Counter()

    for rep in reports:
        if rep.quiz_total and rep.quiz_total > 0:
            total_quizzes_taken += 1
            total_quiz_q += rep.quiz_total
            total_quiz_correct += rep.quiz_correct

        if rep.topics_mastered:
            for t in rep.topics_mastered.split(","):
                cleaned = t.strip()
                if cleaned:
                    mastered_topics_counter[cleaned] += 1

        if rep.topics_for_review:
            for t in rep.topics_for_review.split(","):
                cleaned = t.strip()
                if cleaned:
                    review_topics_counter[cleaned] += 1

    avg_quiz_acc = (
        round((total_quiz_correct / total_quiz_q) * 100.0, 1) if total_quiz_q > 0 else 0.0
    )

    top_mastered = [
        TopicMetricItem(topic=t, student_count=c)
        for t, c in mastered_topics_counter.most_common(6)
    ]
    topics_review = [
        TopicMetricItem(topic=t, student_count=c)
        for t, c in review_topics_counter.most_common(6)
    ]

    # 4. Activity Trends for the past N days
    since_date = datetime.now(timezone.utc) - timedelta(days=timeframe_days)
    since_date_naive = since_date.replace(tzinfo=None)

    recent_sessions_res = await db.execute(
        select(
            func.date(Session.created_at).label("d"),
            func.count(Session.id),
            func.coalesce(func.sum(Session.time_consumed_minutes), 0.0)
        )
        .filter(
            Session.user_id.in_(student_ids),
            Session.created_at >= since_date_naive
        )
        .group_by(func.date(Session.created_at))
        .order_by(func.date(Session.created_at))
    )
    trends_map = {
        str(row[0]): (row[1], float(row[2])) for row in recent_sessions_res.all()
    }

    trends: list[ActivityTrendItem] = []
    for day_idx in range(timeframe_days):
        d_str = (datetime.now(timezone.utc) - timedelta(days=timeframe_days - 1 - day_idx)).strftime("%Y-%m-%d")
        sess_count, mins = trends_map.get(d_str, (0, 0.0))
        trends.append(
            ActivityTrendItem(
                date=d_str,
                sessions_count=sess_count,
                study_minutes=round(mins, 1)
            )
        )

    return OrgAnalyticsOverviewResponse(
        total_students=total_students,
        active_students=active_students,
        disabled_students=disabled_students,
        max_students=org.max_students,
        total_sessions=total_sessions,
        total_study_hours=total_study_hours,
        average_quiz_accuracy=avg_quiz_acc,
        total_quizzes_taken=total_quizzes_taken,
        activity_trends=trends,
        top_mastered_topics=top_mastered,
        topics_needing_review=topics_review,
    )


async def get_student_detail_analytics(
    org: Organization,
    student_id: uuid.UUID,
    db: AsyncSession,
) -> StudentDetailAnalyticsResponse:
    student = await get_org_user(org, student_id, db)

    # Fetch student sessions with reports
    sessions_res = await db.execute(
        select(Session)
        .options(selectinload(Session.report), selectinload(Session.project))
        .filter(Session.user_id == student.id)
        .order_by(desc(Session.created_at))
    )
    sessions = sessions_res.scalars().all()

    total_sessions = len(sessions)
    total_study_mins = sum(float(s.time_consumed_minutes or 0.0) for s in sessions)

    total_quiz_q = 0
    total_quiz_correct = 0
    total_quizzes_taken = 0
    mastered_topics_set: set[str] = set()
    covered_topics_set: set[str] = set()
    review_topics_set: set[str] = set()
    history_items: list[SessionHistoryItem] = []

    for s in sessions:
        score_str = None
        s_covered: list[str] = []
        s_mastered: list[str] = []

        if s.report:
            q_total = int(s.report.quiz_total or 0)
            q_correct = int(s.report.quiz_correct or 0)
            if q_total > 0:
                total_quizzes_taken += 1
                total_quiz_q += q_total
                total_quiz_correct += q_correct
                score_str = f"{q_correct}/{q_total}"

            if s.report.topics_covered:
                for t in str(s.report.topics_covered).split(","):
                    c = t.strip()
                    if c:
                        covered_topics_set.add(c)
                        s_covered.append(c)

            if s.report.topics_mastered:
                for t in str(s.report.topics_mastered).split(","):
                    c = t.strip()
                    if c:
                        mastered_topics_set.add(c)
                        s_mastered.append(c)

            if s.report.topics_for_review:
                for t in str(s.report.topics_for_review).split(","):
                    c = t.strip()
                    if c:
                        review_topics_set.add(c)

        s_duration = float(s.time_consumed_minutes or 0.0)
        history_items.append(
            SessionHistoryItem(
                session_id=s.id,
                session_name=s.name or "Untitled Session",
                project_name=s.project.name if s.project else None,
                created_at=s.created_at,
                duration_minutes=round(s_duration, 1),
                quiz_score=score_str,
                topics_covered=s_covered[:4],
                topics_mastered=s_mastered[:4],
            )
        )

    quiz_acc = (
        round((total_quiz_correct / total_quiz_q) * 100.0, 1) if total_quiz_q > 0 else 0.0
    )

    # Fetch learning profile if exists
    lp_res = await db.execute(
        select(UserLearningProfile).filter(UserLearningProfile.user_id == student.id)
    )
    lp = lp_res.scalars().first()

    # Fetch persona profile if exists
    pp_res = await db.execute(
        select(UserPersonaProfile).filter(UserPersonaProfile.user_id == student.id)
    )
    pp = pp_res.scalars().first()

    learning_style_val = None
    if lp and getattr(lp, "learning_style", None):
        ls = lp.learning_style
        learning_style_val = ls.value if hasattr(ls, "value") else str(ls)

    preferred_pace_val = None
    if lp and getattr(lp, "preferred_pace", None):
        pp_pace = lp.preferred_pace
        preferred_pace_val = pp_pace.value if hasattr(pp_pace, "value") else str(pp_pace)

    teaching_approach_val = None
    if pp and getattr(pp, "communication_style", None):
        cs = pp.communication_style
        teaching_approach_val = cs.value if hasattr(cs, "value") else str(cs)

    student_response = OrgUserResponse(
        id=student.id,
        email=student.email,
        full_name=student.full_name,
        pic=student.pic,
        is_active=student.is_active,
        role=student.role,
        total_sessions=total_sessions,
        total_study_minutes=round(total_study_mins, 1),
    )

    return StudentDetailAnalyticsResponse(
        student=student_response,
        total_sessions=total_sessions,
        total_study_minutes=round(total_study_mins, 1),
        total_quizzes_taken=total_quizzes_taken,
        quiz_accuracy_percentage=quiz_acc,
        topics_mastered=list(mastered_topics_set)[:20],
        topics_covered=list(covered_topics_set)[:20],
        topics_for_review=list(review_topics_set)[:20],
        recent_sessions=history_items[:15],
        learning_style=learning_style_val,
        preferred_pace=preferred_pace_val,
        teaching_approach=teaching_approach_val,
    )
