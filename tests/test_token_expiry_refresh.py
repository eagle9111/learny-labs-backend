import pytest
import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, MagicMock
from app.security.jwt_handler import create_access_token, create_refresh_token, verify_token
from app.shared.services.auth_service import refresh_user_token
from app.models.user import User
from app.common.enums import OrgUserRole

@pytest.mark.asyncio
async def test_access_token_short_expiry_and_refresh_flow():
    user_id = "11111111-2222-3333-4444-555555555555"

    # 1. Create a token that is valid for 1 second, and an already-expired token (-5 seconds)
    valid_access_token = create_access_token(subject=user_id, expires_delta=timedelta(minutes=15))
    expired_access_token = create_access_token(subject=user_id, expires_delta=timedelta(seconds=-5))
    valid_refresh_token = create_refresh_token(subject=user_id, expires_delta=timedelta(days=30))

    # 2. Immediately verify valid access token -> should succeed
    verified_uid = verify_token(valid_access_token, is_refresh=False)
    assert verified_uid == user_id

    # 3. Verify expired access token -> MUST fail (returns None)
    expired_uid = verify_token(expired_access_token, is_refresh=False)
    assert expired_uid is None, "Expired access token should return None"

    # 4. Verify refresh token is still valid
    refresh_uid = verify_token(valid_refresh_token, is_refresh=True)
    assert refresh_uid == user_id, "Refresh token should remain valid"

    # 5. Mock database to test refresh_user_token service
    mock_user = User(
        id=user_id,
        email="teststudent@example.com",
        full_name="Test Student",
        is_active=True,
        role=OrgUserRole.STUDENT,
    )
    mock_db = AsyncMock()
    mock_result = MagicMock()
    mock_result.scalars.return_value.first.return_value = mock_user
    mock_db.execute.return_value = mock_result

    # 6. Execute token refresh using the valid refresh token
    user, new_access_token, new_refresh_token = await refresh_user_token(valid_refresh_token, mock_db)

    assert user.id == user_id
    assert new_access_token is not None
    assert new_refresh_token is not None

    # 7. Verify new access token works
    new_verified_uid = verify_token(new_access_token, is_refresh=False)
    assert new_verified_uid == user_id, "Newly issued access token should be valid"
