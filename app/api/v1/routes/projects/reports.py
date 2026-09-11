from uuid import UUID
from datetime import timedelta, datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from app.core.rate_limiter import limiter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.common.enums import OrgUserRole
from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.user_learning_profile import UserLearningProfile
from app.schemas.project_report_schema import (
    ProjectReportResponse, 
    ProjectReportSummary, 
    LearningProfileSchema, 
    SessionReportSummary
)

router = APIRouter()

@router.get("/{project_id}/reports", response_model=ProjectReportResponse)
@limiter.limit("30/minute")
async def get_project_reports(
    request: Request,
    project_id: UUID,
    time_filter: str = Query("all_time", description="Filter by time: all_time, today, last_7_days"),
    sort_order: str = Query("newest", description="Sort by date: newest, oldest"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # 1. Verify project ownership or Super Admin access
    query = select(Project)
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        query = query.filter(Project.id == project_id, Project.user_id == current_user.id)
    else:
        query = query.filter(Project.id == project_id)

    result = await db.execute(query)
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    # 2. Build session query with eager loading for reports and memory
    query = select(SessionModel).options(
        selectinload(SessionModel.report),
        selectinload(SessionModel.memory)
    ).filter(SessionModel.project_id == project.id)

    # 3. Apply Time Filter
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if time_filter == 'today':
        start_of_day = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(SessionModel.created_at >= start_of_day)
    elif time_filter == 'yesterday':
        start_of_yesterday = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        start_of_today = now.replace(hour=0, minute=0, second=0, microsecond=0)
        query = query.filter(SessionModel.created_at >= start_of_yesterday, SessionModel.created_at < start_of_today)
    elif time_filter == 'last_7_days':
        start_of_7_days = now - timedelta(days=7)
        query = query.filter(SessionModel.created_at >= start_of_7_days)

    # 4. Apply Sorting
    if sort_order == 'oldest':
        query = query.order_by(SessionModel.created_at.asc())
    else:
        query = query.order_by(SessionModel.created_at.desc())

    # 5. Fetch Sessions
    result_sessions = await db.execute(query)
    sessions = result_sessions.scalars().all()

    # 6. Fetch Learning Profile
    target_user_id = project.user_id if current_user.role == OrgUserRole.SUPER_ADMIN else current_user.id
    result_lp = await db.execute(select(UserLearningProfile).filter(UserLearningProfile.user_id == target_user_id))
    learning_profile_db = result_lp.scalars().first()
    
    lp_schema = None
    if learning_profile_db:
        lp_schema = LearningProfileSchema(
            learning_style=learning_profile_db.learning_style.value if hasattr(learning_profile_db.learning_style, 'value') else str(learning_profile_db.learning_style),
            preferred_pace=learning_profile_db.preferred_pace.value if hasattr(learning_profile_db.preferred_pace, 'value') else str(learning_profile_db.preferred_pace),
            interests=str(learning_profile_db.interests or ""),
            strengths=str(learning_profile_db.strengths or ""),
            weaknesses=str(learning_profile_db.weaknesses or ""),
            goals=str(learning_profile_db.goals or "")
        )

    # 7. Aggregate Data
    total_time = 0
    total_quizzes = 0
    total_correct = 0
    mastered_topics_set = set()
    misconceptions_set = set()
    session_reports = []

    for s in sessions:
        total_time += (s.time_consumed_minutes or 0)
        
        # Grab report data if available
        topics_covered = ""
        topics_mastered = ""
        topics_pending = ""
        topics_for_review = ""
        key_takeaways = ""
        suggested_next_steps = ""
        q_total = 0
        q_correct = 0
        summary = ""
        greeting = ""

        if s.report:
            topics_covered = s.report.topics_covered or ""
            key_takeaways = s.report.key_takeaways or ""
            suggested_next_steps = s.report.suggested_next_steps or ""
            # Fallback to report for topics if memory doesn't exist
            if not s.memory:
                topics_mastered = s.report.topics_mastered or ""
                topics_for_review = s.report.topics_for_review or ""
                q_total = s.report.quiz_total or 0
                q_correct = s.report.quiz_correct or 0
        
        if s.memory:
            topics_mastered = s.memory.topics_mastered or topics_mastered
            topics_pending = s.memory.topics_pending or topics_pending
            q_total = s.memory.quiz_total or 0
            q_correct = s.memory.quiz_correct or 0
            summary = s.memory.summary or ""
            greeting = s.memory.greeting_context or ""
            
            if s.memory.detected_misconceptions:
                for m in [x.strip() for x in str(s.memory.detected_misconceptions).split(",") if x.strip()]:
                    if m.lower() not in ["none", "n/a", "null", ""]:
                        misconceptions_set.add(m)

        if topics_mastered:
            for t in [x.strip() for x in str(topics_mastered).split(",") if x.strip()]:
                if t.lower() not in ["none", "n/a", "null", ""]:
                    mastered_topics_set.add(t)

        total_quizzes += q_total
        total_correct += q_correct

        session_reports.append(SessionReportSummary(
            session_id=s.id,
            session_name=str(s.name) if s.name else "Unnamed Session",
            created_at=s.created_at,  # type: ignore
            duration_minutes=int(s.time_consumed_minutes) if s.time_consumed_minutes else 0,  # type: ignore
            topics_covered=topics_covered,
            topics_mastered=topics_mastered,
            topics_pending=topics_pending,
            topics_for_review=topics_for_review,
            key_takeaways=key_takeaways,
            suggested_next_steps=suggested_next_steps,
            quiz_total=q_total,
            quiz_correct=q_correct,
            summary=summary,
            greeting_context=greeting
        ))

    avg_acc = 0.0
    if total_quizzes > 0:
        avg_acc = round((total_correct / total_quizzes) * 100, 1)

    summary_data = ProjectReportSummary(
        total_sessions=len(sessions),
        total_time_minutes=int(total_time),  # type: ignore
        total_quizzes=total_quizzes,
        total_correct=total_correct,
        avg_accuracy_percentage=avg_acc,
        topics_mastered_count=len(mastered_topics_set)
    )

    return ProjectReportResponse(
        summary=summary_data,
        learning_profile=lp_schema,
        misconceptions=list(misconceptions_set),
        session_reports=session_reports
    )
