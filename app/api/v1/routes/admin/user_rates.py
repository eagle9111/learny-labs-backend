from typing import Optional
from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.models.user import User
from app.security.dependencies import get_current_admin_user
from app.core.rate_limiter import limiter
from app.common.enums import AdminReviewRatingFilter, AdminReviewSortBy
from app.schemas.admin_review_schema import AdminReviewListResponse
from app.shared.services.admin_review_service import admin_review_service

router = APIRouter()


@router.get("", response_model=AdminReviewListResponse)
@limiter.limit("60/minute")
async def get_admin_user_rates(
    request: Request,
    rating: AdminReviewRatingFilter = Query(
        AdminReviewRatingFilter.ALL,
        description="Filter by star rating (1 to 5, or all)",
    ),
    sort_by: AdminReviewSortBy = Query(
        AdminReviewSortBy.NEWEST,
        description="Sort by newest, oldest, highest rating, or lowest rating",
    ),
    search: Optional[str] = Query(
        None,
        description="Search by user name, email, feedback text, or session name",
    ),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(15, ge=1, le=100, description="Items per page"),
    db: AsyncSession = Depends(get_db),
    admin: User = Depends(get_current_admin_user),
):
    """
    List user app reviews and star ratings.
    Requires Superadmin privileges.
    """
    return await admin_review_service.list_user_rates(
        db=db,
        rating_filter=rating,
        sort_by=sort_by,
        search=search,
        page=page,
        page_size=page_size,
    )
