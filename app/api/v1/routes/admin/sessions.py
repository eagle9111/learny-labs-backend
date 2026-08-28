import uuid
from typing import Optional
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.connection import get_db
from app.models.user import User
from app.security.dependencies import get_current_admin_user
from app.core.rate_limiter import limiter
from app.schemas.admin_session_schema import (
    AdminSessionListResponse,
    AdminSessionDetailResponse,
)
from app.shared.services.admin_session_service import (
    list_admin_sessions,
    get_admin_session_details,
)

router = APIRouter()


@router.get("", response_model=AdminSessionListResponse)
@limiter.limit("60/minute")
async def get_admin_sessions(
    request: Request,
    search: Optional[str] = Query(None, description="Search term for session name, goal, user name/email, or project"),
    user_id: Optional[uuid.UUID] = Query(None, description="Filter sessions by user ID"),
    org_id: Optional[uuid.UUID] = Query(None, description="Filter sessions by organization ID"),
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
