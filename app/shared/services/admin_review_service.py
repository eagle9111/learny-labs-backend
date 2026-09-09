import math
from typing import Optional
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, desc, asc, or_
from app.models.app_review import AppReview
from app.models.user import User
from app.models.session import Session
from app.common.enums import AdminReviewRatingFilter, AdminReviewSortBy
from app.schemas.admin_review_schema import (
    AdminReviewItemResponse,
    AdminReviewListResponse,
)


class AdminReviewService:
    @staticmethod
    async def list_user_rates(
        db: AsyncSession,
        rating_filter: AdminReviewRatingFilter = AdminReviewRatingFilter.ALL,
        sort_by: AdminReviewSortBy = AdminReviewSortBy.NEWEST,
        search: Optional[str] = None,
        page: int = 1,
        page_size: int = 15,
    ) -> AdminReviewListResponse:
        """
        List all user ratings and feedback for the admin portal with search,
        rating filter, sorting, and pagination using safe parameterized queries.
        """
        page = max(1, page)
        page_size = max(1, min(100, page_size))
        offset = (page - 1) * page_size

        # Base query joining AppReview with User and optionally Session
        base_query = (
            select(
                AppReview,
                User.full_name.label("user_name"),
                User.email.label("user_email"),
                User.pic.label("user_pic"),
                Session.name.label("session_name"),
            )
            .join(User, AppReview.user_id == User.id)
            .outerjoin(Session, AppReview.session_id == Session.id)
        )

        filters = []

        # Rating filter
        if rating_filter != AdminReviewRatingFilter.ALL:
            try:
                target_rating = int(rating_filter.value)
                filters.append(AppReview.rating == target_rating)
            except ValueError:
                pass

        # Search term filter (safe parameterized ilike)
        if search and search.strip():
            term = f"%{search.strip()}%"
            filters.append(
                or_(
                    User.full_name.ilike(term),
                    User.email.ilike(term),
                    AppReview.feedback_text.ilike(term),
                    Session.name.ilike(term),
                )
            )

        if filters:
            for f in filters:
                base_query = base_query.filter(f)

        # Count total matching records
        count_query = select(func.count(AppReview.id)).select_from(AppReview).join(User, AppReview.user_id == User.id).outerjoin(Session, AppReview.session_id == Session.id)
        if filters:
            for f in filters:
                count_query = count_query.filter(f)
        count_res = await db.execute(count_query)
        total = count_res.scalar() or 0

        # Sorting
        if sort_by == AdminReviewSortBy.OLDEST:
            base_query = base_query.order_by(asc(AppReview.created_at))
        elif sort_by == AdminReviewSortBy.RATING_HIGH:
            base_query = base_query.order_by(desc(AppReview.rating), desc(AppReview.created_at))
        elif sort_by == AdminReviewSortBy.RATING_LOW:
            base_query = base_query.order_by(asc(AppReview.rating), desc(AppReview.created_at))
        else:  # NEWEST
            base_query = base_query.order_by(desc(AppReview.created_at))

        # Paginated fetch
        paginated_query = base_query.offset(offset).limit(page_size)
        rows_res = await db.execute(paginated_query)
        rows = rows_res.all()

        items = [
            AdminReviewItemResponse(
                id=row.AppReview.id,
                user_id=row.AppReview.user_id,
                user_name=row.user_name or "Anonymous User",
                user_email=row.user_email or "",
                user_pic=row.user_pic,
                rating=row.AppReview.rating,
                feedback_text=row.AppReview.feedback_text,
                session_id=row.AppReview.session_id,
                session_name=row.session_name,
                created_at=row.AppReview.created_at,
                updated_at=row.AppReview.updated_at,
            )
            for row in rows
        ]

        # Overall average rating across all reviews
        avg_query = select(
            func.coalesce(func.avg(AppReview.rating), 0.0)
        )
        avg_res = await db.execute(avg_query)
        average_rating = round(float(avg_res.scalar() or 0.0), 2)

        # Rating breakdown (1 to 5 stars)
        breakdown_query = select(
            AppReview.rating,
            func.count(AppReview.id)
        ).group_by(AppReview.rating)
        breakdown_res = await db.execute(breakdown_query)
        breakdown_dict = {1: 0, 2: 0, 3: 0, 4: 0, 5: 0}
        for star, cnt in breakdown_res.all():
            if star in breakdown_dict:
                breakdown_dict[star] = cnt

        total_pages = math.ceil(total / page_size) if total > 0 else 1

        return AdminReviewListResponse(
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            average_rating=average_rating,
            rating_breakdown=breakdown_dict,
        )


admin_review_service = AdminReviewService()
