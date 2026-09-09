from fastapi import APIRouter, Depends, status
from sqlalchemy.ext.asyncio import AsyncSession
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.schemas.app_review import AppReviewCreate, AppReviewResponse, AppReviewStatusResponse
from app.shared.services.app_review_service import app_review_service

router = APIRouter(tags=["reviews"])

@router.post("", response_model=AppReviewResponse, status_code=status.HTTP_201_CREATED)
async def submit_app_review(
    data: AppReviewCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Submits or updates an app rating and optional feedback for the authenticated user.
    """
    review = await app_review_service.create_or_update_review(db, current_user.id, data)
    return review

@router.put("", response_model=AppReviewResponse, status_code=status.HTTP_200_OK)
async def update_app_review(
    data: AppReviewCreate,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Updates an existing app rating and feedback for the authenticated user.
    """
    review = await app_review_service.create_or_update_review(db, current_user.id, data)
    return review

@router.get("/status", response_model=AppReviewStatusResponse)
async def get_app_review_status(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Checks if the authenticated user has already submitted a review and returns the review details.
    """
    has_reviewed, latest_rating, latest_review = await app_review_service.get_user_review_status(db, current_user.id)
    return AppReviewStatusResponse(
        has_reviewed=has_reviewed,
        latest_rating=latest_rating,
        reviewed_at=latest_review.created_at if latest_review else None,
        review=AppReviewResponse.model_validate(latest_review) if latest_review else None,
    )

@router.delete("", status_code=status.HTTP_200_OK)
async def delete_app_review(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    """
    Deletes the authenticated user's review.
    """
    deleted = await app_review_service.delete_user_review(db, current_user.id)
    return {"status": "deleted", "deleted": deleted}
