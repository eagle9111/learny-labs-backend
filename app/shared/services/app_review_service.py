import uuid
import logging
from typing import Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.app_review import AppReview
from app.schemas.app_review import AppReviewCreate

logger = logging.getLogger(__name__)

class AppReviewService:
    """
    Business logic service for managing user app reviews and satisfaction feedback.
    """

    async def create_or_update_review(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        data: AppReviewCreate
    ) -> AppReview:
        # Check if the user already has a review; if so, update their latest rating/feedback
        res = await db.execute(
            select(AppReview)
            .filter(AppReview.user_id == user_id)
            .order_by(AppReview.created_at.desc())
        )
        existing = res.scalars().first()

        clean_feedback = data.feedback_text.strip() if data.feedback_text else None

        if existing:
            existing.rating = data.rating
            existing.feedback_text = clean_feedback
            if data.session_id:
                existing.session_id = data.session_id
            await db.commit()
            await db.refresh(existing)
            logger.info(f"[AppReviewService] Updated review for user {user_id}: {existing.rating} stars")
            return existing

        review = AppReview(
            user_id=user_id,
            rating=data.rating,
            feedback_text=clean_feedback,
            session_id=data.session_id,
        )
        db.add(review)
        await db.commit()
        await db.refresh(review)
        logger.info(f"[AppReviewService] Created new review for user {user_id}: {review.rating} stars")
        return review

    async def delete_user_review(
        self,
        db: AsyncSession,
        user_id: uuid.UUID
    ) -> bool:
        """
        Deletes the review(s) submitted by the given user.
        """
        res = await db.execute(
            select(AppReview)
            .filter(AppReview.user_id == user_id)
        )
        reviews = res.scalars().all()
        if not reviews:
            return False

        for r in reviews:
            await db.delete(r)
        await db.commit()
        logger.info(f"[AppReviewService] Deleted review for user {user_id}")
        return True

    async def get_user_review_status(
        self,
        db: AsyncSession,
        user_id: uuid.UUID
    ) -> Tuple[bool, Optional[int], Optional[AppReview]]:
        res = await db.execute(
            select(AppReview)
            .filter(AppReview.user_id == user_id)
            .order_by(AppReview.created_at.desc())
        )
        latest = res.scalars().first()
        if latest:
            return True, latest.rating, latest
        return False, None, None

app_review_service = AppReviewService()
