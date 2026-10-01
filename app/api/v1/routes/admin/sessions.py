import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.connection import get_db
from app.models.user import User
from app.security.dependencies import get_current_admin_user
from app.core.rate_limiter import limiter
from app.common.enums import AdminSessionStatusFilter
from app.schemas.admin_session_schema import (
    AdminSessionListResponse,
    AdminSessionDetailResponse,
    AdminSessionToggleFlagRequest,
    AdminSessionToggleFlagResponse,
    AdminSessionEconomicsResponse,
)
from app.shared.services.admin_session_service import (
    list_admin_sessions,
    get_admin_session_details,
    toggle_admin_session_flag,
    get_admin_session_economics,
)

router = APIRouter()


@router.get("", response_model=AdminSessionListResponse)
@limiter.limit("60/minute")
async def get_admin_sessions(
    request: Request,
    search: Optional[str] = Query(None, description="Search term for session name, goal, user name/email, or project"),
    user_id: Optional[uuid.UUID] = Query(None, description="Filter sessions by user ID"),
    org_id: Optional[uuid.UUID] = Query(None, description="Filter sessions by organization ID"),
    status: AdminSessionStatusFilter = Query(AdminSessionStatusFilter.ALL, description="Filter sessions by status (all, active, blocked)"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(15, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
):
    """
    List user learning sessions with token consumption, time spent, and owner information.
    Requires Superadmin privileges.
    """
    return await list_admin_sessions(
        db=db,
        search=search,
        user_id=user_id,
        org_id=org_id,
        status=status,
        page=page,
        page_size=page_size,
    )


@router.get("/economics", response_model=AdminSessionEconomicsResponse)
@limiter.limit("60/minute")
async def get_session_unit_economics(
    request: Request,
    input_cost_per_m: float = Query(0.14, ge=0.0, description="Cost in USD per 1M input tokens"),
    output_cost_per_m: float = Query(0.28, ge=0.0, description="Cost in USD per 1M output tokens"),
    full_hour_session_cost: float = Query(1.0, ge=0.0, description="Target/billed cost in USD for a 60-minute session"),
    search: Optional[str] = Query(None, description="Search term for session name or user email"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(15, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
):
    """
    Compute unit economics and profit/loss breakdown for sessions dynamically based on token and hour rates.
    Requires Superadmin privileges.
    """
    return await get_admin_session_economics(
        db=db,
        input_cost_per_m=input_cost_per_m,
        output_cost_per_m=output_cost_per_m,
        full_hour_session_cost=full_hour_session_cost,
        search=search,
        page=page,
        page_size=page_size,
    )


@router.get("/{session_id}", response_model=AdminSessionDetailResponse)
@limiter.limit("60/minute")
async def get_admin_session_by_id(
    request: Request,
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
):
    """
    Get detailed breakdown of a session, including token metrics, report feedback, and transcripts.
    Requires Superadmin privileges.
    """
    return await get_admin_session_details(
        db=db,
        session_id=session_id,
    )


@router.patch("/{session_id}/toggle-flag", response_model=AdminSessionToggleFlagResponse)
@limiter.limit("30/minute")
async def toggle_session_flag(
    request: Request,
    session_id: uuid.UUID,
    payload: Optional[AdminSessionToggleFlagRequest] = None,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
):
    """
    Toggle session flagged/banned status from paused to active and vice versa.
    Requires Superadmin privileges.
    """
    reason = payload.reason if payload else None
    addon_tokens = payload.addon_tokens if payload else None
    return await toggle_admin_session_flag(
        db=db,
        session_id=session_id,
        reason=reason,
        addon_tokens=addon_tokens,
    )


@router.patch("/{session_id}/unflag")
@limiter.limit("30/minute")
async def unflag_session(
    request: Request,
    session_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
):
    """
    Unflag a session that was paused by the fair usage protection system.
    Requires Superadmin privileges.
    """
    from app.models.session import Session as SessionModel
    from sqlalchemy.future import select

    result = await db.execute(select(SessionModel).filter(SessionModel.id == session_id))
    session = result.scalars().first()
    if not session:
        from fastapi import HTTPException, status as http_status
        raise HTTPException(status_code=http_status.HTTP_404_NOT_FOUND, detail="Session not found")

    from app.shared.services.fair_usage_service import fair_usage_service
    await fair_usage_service.unflag_session(db, session)

    return {
        "status": "unflagged",
        "session_id": str(session_id),
        "token_allowance_addon": session.token_allowance_addon,
        "unbanned_at": session.unbanned_at,
    }
