import uuid
from datetime import datetime, timezone
import pytest
from unittest.mock import AsyncMock, MagicMock
from app.common.enums import AdminReviewRatingFilter, AdminReviewSortBy
from app.models.app_review import AppReview
from app.shared.services.admin_review_service import admin_review_service


@pytest.mark.asyncio
async def test_admin_review_service_list_user_rates():
    mock_db = AsyncMock()

    # Setup mock rows
    mock_review = AppReview(
        id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        rating=5,
        feedback_text="Amazing AI tutor experience!",
        session_id=uuid.uuid4(),
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )

    mock_row = MagicMock()
    mock_row.AppReview = mock_review
    mock_row.user_name = "Alex Johnson"
    mock_row.user_email = "alex@example.com"
    mock_row.user_pic = "https://example.com/pic.jpg"
    mock_row.session_name = "Calculus Derivatives"

    # Mock count_res
    res_count = MagicMock()
    res_count.scalar.return_value = 1

    # Mock rows_res
    res_rows = MagicMock()
    res_rows.all.return_value = [mock_row]

    # Mock avg_res
    res_avg = MagicMock()
    res_avg.scalar.return_value = 5.0

    # Mock breakdown_res
    res_breakdown = MagicMock()
    res_breakdown.all.return_value = [(5, 1)]

    mock_db.execute.side_effect = [
        res_count,
        res_rows,
        res_avg,
        res_breakdown,
    ]

    result = await admin_review_service.list_user_rates(
        db=mock_db,
        rating_filter=AdminReviewRatingFilter.ALL,
        sort_by=AdminReviewSortBy.NEWEST,
        page=1,
        page_size=10,
    )

    assert result.total == 1
    assert len(result.items) == 1
    assert result.items[0].rating == 5
    assert result.items[0].user_name == "Alex Johnson"
    assert result.items[0].session_name == "Calculus Derivatives"
    assert result.average_rating == 5.0
    assert result.rating_breakdown[5] == 1
