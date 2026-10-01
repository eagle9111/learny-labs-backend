import uuid
from typing import Optional, List
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_, desc
from sqlalchemy.orm import selectinload

from app.models.session import Session
from app.models.user import User
from app.models.project import Project
from app.models.organization import Organization
from app.models.session_report import SessionReport
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.common.enums import AdminSessionStatusFilter
from app.schemas.admin_session_schema import (
    AdminSessionListItem,
    AdminSessionListResponse,
    AdminSessionDetailResponse,
    AdminSessionTranscriptItem,
    AdminSessionToggleFlagResponse,
    AdminSessionEconomicsItem,
    AdminSessionEconomicsResponse,
)


async def list_admin_sessions(
    db: AsyncSession,
    search: Optional[str] = None,
    user_id: Optional[uuid.UUID] = None,
    org_id: Optional[uuid.UUID] = None,
    status: AdminSessionStatusFilter = AdminSessionStatusFilter.ALL,
    page: int = 1,
    page_size: int = 15,
) -> AdminSessionListResponse:
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    # Global KPI aggregations
    totals_query = select(
        func.coalesce(func.sum(Session.input_tokens + Session.output_tokens), 0),
        func.coalesce(func.sum(Session.time_consumed_minutes), 0.0),
    )
    totals_res = await db.execute(totals_query)
    total_tokens_consumed, total_study_minutes = totals_res.one()

    # Blocked/paused sessions count aggregation
    blocked_count_query = select(func.count(Session.id)).filter(Session.is_flagged == True)
    if user_id:
        blocked_count_query = blocked_count_query.filter(Session.user_id == user_id)
    if org_id:
        blocked_count_query = blocked_count_query.join(User, Session.user_id == User.id).filter(
            or_(
                User.organization_id == org_id,
                User.organization.has(Organization.id == org_id),
            )
        )
    blocked_count_res = await db.execute(blocked_count_query)
    blocked_sessions_count = blocked_count_res.scalar() or 0

    # Base query joined with User
    query = (
        select(Session)
        .join(User, Session.user_id == User.id)
        .outerjoin(Project, Session.project_id == Project.id)
        .options(
            selectinload(Session.user).selectinload(User.member_of_organization),
            selectinload(Session.user).selectinload(User.organization),
            selectinload(Session.project),
            selectinload(Session.report),
        )
    )

    # Filters
    if user_id:
        query = query.filter(Session.user_id == user_id)

    if org_id:
        query = query.filter(
            or_(
                User.organization_id == org_id,
                User.organization.has(Organization.id == org_id),
            )
        )

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Session.name).like(term),
                func.lower(Session.learning_goal).like(term),
                func.lower(User.email).like(term),
                func.lower(User.full_name).like(term),
                func.lower(Project.name).like(term),
            )
        )

    # Status filter: Active vs Blocked
    if status == AdminSessionStatusFilter.BLOCKED:
        query = query.filter(Session.is_flagged == True)
    elif status == AdminSessionStatusFilter.ACTIVE:
        query = query.filter(or_(Session.is_flagged == False, Session.is_flagged.is_(None)))

    # Count total matching query
    count_query = select(func.count()).select_from(query.subquery())
    total_res = await db.execute(count_query)
    total = total_res.scalar() or 0

    # Paginate and order by newest first
    query = query.order_by(desc(Session.created_at)).offset(offset).limit(page_size)
    result = await db.execute(query)
    sessions = result.scalars().all()

    # Pre-fetch transcript counts for these sessions
    session_ids = [s.id for s in sessions]
    transcript_counts = {}
    if session_ids:
        tc_res = await db.execute(
            select(SessionTranscript.session_id, func.count(SessionTranscript.id))
            .filter(SessionTranscript.session_id.in_(session_ids))
            .group_by(SessionTranscript.session_id)
        )
        for s_id, count in tc_res.all():
            transcript_counts[s_id] = count

    items: List[AdminSessionListItem] = []
    for s in sessions:
        user = s.user
        project = s.project
        report = s.report

        # Determine organization name
        org_name = None
        org_id_val = None
        if user:
            if user.member_of_organization:
                org_name = user.member_of_organization.org_name
                org_id_val = user.member_of_organization.id
            elif user.organization:
                org_name = user.organization.org_name
                org_id_val = user.organization.id

        total_tokens = (s.input_tokens or 0) + (s.output_tokens or 0)
        
        # Calculate mastery score percentage if report exists
        mastery_score = None
        if report and report.quiz_total > 0:
            mastery_score = round((report.quiz_correct / report.quiz_total) * 100, 1)

        items.append(
            AdminSessionListItem(
                id=s.id,
                name=s.name,
                learning_goal=s.learning_goal,
                user_id=s.user_id,
                user_name=user.full_name if user else None,
                user_email=user.email if user else "",
                user_role=user.role.value if (user and hasattr(user.role, 'value')) else str(user.role if user else ""),
                organization_id=org_id_val,
                organization_name=org_name,
                project_id=s.project_id,
                project_name=project.name if project else None,
                input_tokens=s.input_tokens or 0,
                output_tokens=s.output_tokens or 0,
                total_tokens=total_tokens,
                time_consumed_minutes=round(s.time_consumed_minutes or 0.0, 2),
                max_time_minutes=s.max_time_minutes or 15,
                auto_ping_count=s.auto_ping_count or 0,
                has_report=report is not None,
                mastery_score=mastery_score,
                transcripts_count=transcript_counts.get(s.id, 0),
                is_flagged=bool(s.is_flagged),
                flag_reason=s.flag_reason,
                flagged_at=s.flagged_at,
                token_allowance_addon=s.token_allowance_addon or 0,
                unbanned_at=s.unbanned_at,
                created_at=s.created_at,
                last_resumed_at=s.last_resumed_at,
            )
        )

    total_pages = max(1, (total + page_size - 1) // page_size)

    return AdminSessionListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        total_tokens_consumed=int(total_tokens_consumed),
        total_study_minutes=round(float(total_study_minutes), 2),
        blocked_sessions_count=blocked_sessions_count,
    )


async def get_admin_session_details(
    db: AsyncSession,
    session_id: uuid.UUID,
) -> AdminSessionDetailResponse:
    query = (
        select(Session)
        .options(
            selectinload(Session.user).selectinload(User.member_of_organization),
            selectinload(Session.user).selectinload(User.organization),
            selectinload(Session.project),
            selectinload(Session.report),
            selectinload(Session.transcripts),
            selectinload(Session.board_notes),
        )
        .filter(Session.id == session_id)
    )
    result = await db.execute(query)
    session = result.scalars().first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    user = session.user
    project = session.project
    report = session.report

    org_name = None
    org_id_val = None
    if user:
        if user.member_of_organization:
            org_name = user.member_of_organization.org_name
            org_id_val = user.member_of_organization.id
        elif user.organization:
            org_name = user.organization.org_name
            org_id_val = user.organization.id

    total_tokens = (session.input_tokens or 0) + (session.output_tokens or 0)

    # Mastery score
    mastery_score = None
    if report and report.quiz_total > 0:
        mastery_score = round((report.quiz_correct / report.quiz_total) * 100, 1)

    # Transcripts
    recent_transcripts = []
    if session.transcripts:
        # Take the first/latest 30 transcripts
        for t in session.transcripts[:30]:
            recent_transcripts.append(
                AdminSessionTranscriptItem(
                    id=t.id,
                    role=t.sender,
                    content=t.text,
                    created_at=t.created_at,
                )
            )

    return AdminSessionDetailResponse(
        id=session.id,
        name=session.name,
        learning_goal=session.learning_goal,
        user_id=session.user_id,
        user_name=user.full_name if user else None,
        user_email=user.email if user else "",
        user_role=user.role.value if (user and hasattr(user.role, 'value')) else str(user.role if user else ""),
        organization_id=org_id_val,
        organization_name=org_name,
        project_id=session.project_id,
        project_name=project.name if project else None,
        input_tokens=session.input_tokens or 0,
        output_tokens=session.output_tokens or 0,
        total_tokens=total_tokens,
        time_consumed_minutes=round(session.time_consumed_minutes or 0.0, 2),
        max_time_minutes=session.max_time_minutes or 15,
        auto_ping_count=session.auto_ping_count or 0,
        is_flagged=bool(session.is_flagged),
        flag_reason=session.flag_reason,
        flagged_at=session.flagged_at,
        token_allowance_addon=session.token_allowance_addon or 0,
        unbanned_token_floor=session.unbanned_token_floor or 0,
        unbanned_at=session.unbanned_at,
        created_at=session.created_at,
        last_resumed_at=session.last_resumed_at,
        has_report=report is not None,
        mastery_score=mastery_score,
        report_summary=report.key_takeaways if report else None,
        report_feedback=report.suggested_next_steps if report else None,
        transcripts_count=len(session.transcripts) if session.transcripts else 0,
        recent_transcripts=recent_transcripts,
        board_notes_count=len(session.board_notes) if session.board_notes else 0,
    )


async def toggle_admin_session_flag(
    db: AsyncSession,
    session_id: uuid.UUID,
    reason: Optional[str] = None,
    addon_tokens: Optional[int] = None,
) -> AdminSessionToggleFlagResponse:
    result = await db.execute(select(Session).filter(Session.id == session_id))
    session = result.scalars().first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    from app.shared.services.fair_usage_service import fair_usage_service, EXTREME_TOKEN_LIFETIME

    if session.is_flagged:
        granted_addon = addon_tokens if addon_tokens is not None else EXTREME_TOKEN_LIFETIME
        await fair_usage_service.unflag_session(db, session, addon_tokens=granted_addon)
        message = f"Session unbanned successfully! Granted +{granted_addon:,} token allowance addon and reset fair-usage sliding metrics."
    else:
        from datetime import datetime, timezone
        session.is_flagged = True
        session.flag_reason = reason or "admin_manual"
        session.flagged_at = datetime.now(timezone.utc).replace(tzinfo=None)
        await db.commit()
        await db.refresh(session)
        message = "Session flagged and paused under fair usage protection."

    return AdminSessionToggleFlagResponse(
        session_id=str(session.id),
        is_flagged=session.is_flagged,
        flag_reason=session.flag_reason,
        flagged_at=session.flagged_at,
        token_allowance_addon=session.token_allowance_addon or 0,
        unbanned_at=session.unbanned_at,
        message=message,
    )


async def get_admin_session_economics(
    db: AsyncSession,
    input_cost_per_m: float = 0.14,
    output_cost_per_m: float = 0.28,
    full_hour_session_cost: float = 1.0,
    search: Optional[str] = None,
    page: int = 1,
    page_size: int = 15,
) -> AdminSessionEconomicsResponse:
    """
    Computes real-time unit economics and profitability analysis for sessions:
    - Calculates LLM token cost based on live input/output rates per 1M tokens.
    - Benchmarks against full-hour session target valuation.
    - Determines net margin and profit/loss status per session and across the page.
    """
    page = max(1, page)
    page_size = max(1, min(100, page_size))
    offset = (page - 1) * page_size

    # Base query joined with User
    query = (
        select(Session)
        .join(User, Session.user_id == User.id)
        .options(selectinload(Session.user))
        .order_by(desc(Session.created_at))
    )

    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        query = query.filter(
            or_(
                func.lower(Session.name).like(term),
                func.lower(User.email).like(term),
            )
        )

    count_query = (
        select(func.count(Session.id))
        .join(User, Session.user_id == User.id)
    )
    if search and search.strip():
        term = f"%{search.strip().lower()}%"
        count_query = count_query.filter(
            or_(
                func.lower(Session.name).like(term),
                func.lower(User.email).like(term),
            )
        )

    count_res = await db.execute(count_query)
    total = count_res.scalar() or 0
    total_pages = max(1, (total + page_size - 1) // page_size)

    paginated_query = query.offset(offset).limit(page_size)
    res = await db.execute(paginated_query)
    sessions = res.scalars().all()

    input_rate = max(0.0, float(input_cost_per_m)) / 1_000_000.0
    output_rate = max(0.0, float(output_cost_per_m)) / 1_000_000.0
    hour_rate = max(0.0, float(full_hour_session_cost))

    items: List[AdminSessionEconomicsItem] = []
    for s in sessions:
        user_email = s.user.email if s.user else "Unknown"
        in_tokens = int(s.input_tokens or 0)
        out_tokens = int(s.output_tokens or 0)
        tot_tokens = in_tokens + out_tokens
        duration_mins = float(s.time_consumed_minutes or 0.0)

        tokens_cost = (in_tokens * input_rate) + (out_tokens * output_rate)
        expected_val = (duration_mins / 60.0) * hour_rate
        net_margin = expected_val - tokens_cost
        is_profitable = net_margin >= 0

        items.append(
            AdminSessionEconomicsItem(
                id=s.id,
                name=s.name,
                user_email=user_email,
                time_consumed_minutes=round(duration_mins, 2),
                input_tokens=in_tokens,
                output_tokens=out_tokens,
                total_tokens=tot_tokens,
                tokens_cost=round(tokens_cost, 6),
                expected_session_value=round(expected_val, 4),
                net_margin=round(net_margin, 4),
                is_profitable=is_profitable,
                created_at=s.created_at,
            )
        )

    total_tokens_cost = sum(it.tokens_cost for it in items)
    total_expected_revenue = sum(it.expected_session_value for it in items)
    total_net_margin = total_expected_revenue - total_tokens_cost
    profitable_count = sum(1 for it in items if it.is_profitable)
    loss_count = sum(1 for it in items if not it.is_profitable)

    return AdminSessionEconomicsResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        total_tokens_cost=round(total_tokens_cost, 4),
        total_expected_revenue=round(total_expected_revenue, 4),
        total_net_margin=round(total_net_margin, 4),
        profitable_count=profitable_count,
        loss_count=loss_count,
    )

