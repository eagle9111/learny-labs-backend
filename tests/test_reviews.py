import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from pydantic import ValidationError
from app.schemas.app_review import AppReviewCreate, AppReviewResponse, AppReviewStatusResponse
from app.models.app_review import AppReview
from app.shared.services.app_review_service import AppReviewService

def test_app_review_create_schema_valid():
    schema = AppReviewCreate(rating=5, feedback_text="Amazing app!")
    assert schema.rating == 5
    assert schema.feedback_text == "Amazing app!"
    assert schema.session_id is None

    schema_with_session = AppReviewCreate(
        rating=4,
        feedback_text="Very helpful session",
        session_id=uuid.uuid4()
    )
    assert schema_with_session.rating == 4
    assert schema_with_session.session_id is not None

def test_app_review_create_schema_rejects_invalid_ratings():
    with pytest.raises(ValidationError):
        AppReviewCreate(rating=0)

    with pytest.raises(ValidationError):
        AppReviewCreate(rating=6)

    with pytest.raises(ValidationError):
        AppReviewCreate(rating=-1)

@pytest.mark.asyncio
async def test_app_review_service_create_new():
    service = AppReviewService()
    user_id = uuid.uuid4()
    data = AppReviewCreate(rating=5, feedback_text="  Loved the physics sims!  ")

    mock_db = AsyncMock()
    # No existing review
    mock_execute_res = MagicMock()
    mock_execute_res.scalars().first.return_value = None
    mock_db.execute.return_value = mock_execute_res

    created_review = await service.create_or_update_review(mock_db, user_id, data)

    assert created_review.user_id == user_id
    assert created_review.rating == 5
    assert created_review.feedback_text == "Loved the physics sims!"
    mock_db.add.assert_called_once()
    mock_db.commit.assert_called_once()

@pytest.mark.asyncio
async def test_app_review_service_update_existing():
    service = AppReviewService()
    user_id = uuid.uuid4()
    data = AppReviewCreate(rating=4, feedback_text="Updated feedback")

    existing_review = AppReview(
        id=uuid.uuid4(),
        user_id=user_id,
        rating=3,
        feedback_text="Initial feedback"
    )

    mock_db = AsyncMock()
    mock_execute_res = MagicMock()
    mock_execute_res.scalars().first.return_value = existing_review
    mock_db.execute.return_value = mock_execute_res

    updated = await service.create_or_update_review(mock_db, user_id, data)

    assert updated.rating == 4
    assert updated.feedback_text == "Updated feedback"
    mock_db.commit.assert_called_once()
    mock_db.refresh.assert_called_once_with(existing_review)

@pytest.mark.asyncio
async def test_app_review_service_status():
    service = AppReviewService()
    user_id = uuid.uuid4()

    mock_db = AsyncMock()
    mock_execute_res = MagicMock()
    mock_execute_res.scalars().first.return_value = None
    mock_db.execute.return_value = mock_execute_res

    has_reviewed, rating, rev = await service.get_user_review_status(mock_db, user_id)
    assert has_reviewed is False
    assert rating is None
    assert rev is None

    # When review exists
    existing = AppReview(id=uuid.uuid4(), user_id=user_id, rating=5)
    mock_execute_res.scalars().first.return_value = existing
    has_reviewed, rating, rev = await service.get_user_review_status(mock_db, user_id)
    assert has_reviewed is True
    assert rating == 5
    assert rev == existing


@pytest.mark.asyncio
async def test_app_review_service_delete():
    service = AppReviewService()
    user_id = uuid.uuid4()

    mock_db = AsyncMock()
    mock_execute_res = MagicMock()
    review = AppReview(id=uuid.uuid4(), user_id=user_id, rating=4)
    mock_execute_res.scalars().all.return_value = [review]
    mock_db.execute.return_value = mock_execute_res

    deleted = await service.delete_user_review(mock_db, user_id)
    assert deleted is True
    mock_db.delete.assert_called_once_with(review)
    mock_db.commit.assert_called_once()

