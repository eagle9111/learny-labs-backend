from typing import List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status, Request
from app.core.rate_limiter import limiter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.project import Project
from app.models.session import Session as SessionModel
from app.common.enums import OrgUserRole
from app.schemas.session import SessionResponse, SessionCreate

router = APIRouter()

@router.post("/{project_id}/sessions", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_project_session(
    request: Request,
    project_id: UUID,
    payload: SessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(Project)
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        query = query.filter(Project.id == project_id, Project.user_id == current_user.id)
    else:
        query = query.filter(Project.id == project_id)

    result = await db.execute(query)
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    result_count = await db.execute(select(func.count(SessionModel.id)).filter(SessionModel.project_id == project.id))
    session_count = result_count.scalar() or 0
    if session_count >= 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A project can have at most 10 sessions"
        )

    # Check and deduct credits (1 credit per minute, no extra surcharge)
    from app.shared.services.pricing_service import calculate_session_credits
    required_credits = calculate_session_credits(payload.max_time_minutes)

    user_stmt = select(User).where(User.id == current_user.id).with_for_update().execution_options(populate_existing=True)
    user_res = await db.execute(user_stmt)
    user = user_res.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if user.role != OrgUserRole.SUPER_ADMIN and user.credits < required_credits:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Insufficient credits. Starting a {payload.max_time_minutes}-minute session requires {required_credits} credits (1 credit/min), but your balance is {user.credits} credits. Please top up your balance.",
        )

    if user.credits >= required_credits:
        user.credits -= required_credits

    session = SessionModel(
        user_id=current_user.id,
        project_id=project.id,
        name=payload.name,
        max_time_minutes=payload.max_time_minutes,
        learning_goal=payload.learning_goal
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session

@router.get("/{project_id}/sessions", response_model=List[SessionResponse])
@limiter.limit("30/minute")
async def get_project_sessions(
    request: Request,
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(Project)
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        query = query.filter(Project.id == project_id, Project.user_id == current_user.id)
    else:
        query = query.filter(Project.id == project_id)

    result = await db.execute(query)
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    result_sessions = await db.execute(select(SessionModel).filter(SessionModel.project_id == project.id).order_by(SessionModel.created_at.desc()))
    return list(result_sessions.scalars().all())
