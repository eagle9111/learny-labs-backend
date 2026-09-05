import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from fastapi import HTTPException
from app.models.user import User
from app.common.enums import OrgUserRole, AdminUserStatusFilter, AdminUserAccountTypeFilter
from app.schemas.admin_user_schema import AdminUserUpdateRequest, AdminUserCreateRequest
from app.shared.services.admin_user_service import (
    set_admin_user_status,
    delete_admin_user,
    update_admin_user,
    get_admin_user_details,
)


@pytest.mark.asyncio
async def test_set_admin_user_status_success():
    admin_id = uuid.uuid4()
    target_user_id = uuid.uuid4()
    mock_user = User(
        id=target_user_id,
        email="student@learny-labs.com",
        role=OrgUserRole.STUDENT,
        is_active=True
    )

    mock_db = AsyncMock()
    user_res = MagicMock()
    user_res.scalars.return_value.first.return_value = mock_user
    mock_db.execute.return_value = user_res

    updated = await set_admin_user_status(
        db=mock_db,
        user_id=target_user_id,
        is_active=False,
        current_admin_id=admin_id
    )
    assert updated.is_active is False
    mock_db.commit.assert_awaited_once()


@pytest.mark.asyncio
async def test_set_admin_user_status_blocks_self_deactivation():
    admin_id = uuid.uuid4()
    mock_admin = User(
        id=admin_id,
        email="admin@learny-labs.com",
        role=OrgUserRole.SUPER_ADMIN,
        is_active=True
    )

    mock_db = AsyncMock()
    user_res = MagicMock()
    user_res.scalars.return_value.first.return_value = mock_admin
    mock_db.execute.return_value = user_res

    with pytest.raises(HTTPException) as exc_info:
        await set_admin_user_status(
            db=mock_db,
            user_id=admin_id,
            is_active=False,
            current_admin_id=admin_id
        )
    assert exc_info.value.status_code == 400
    assert "Cannot deactivate your own administrator account" in exc_info.value.detail


@pytest.mark.asyncio
async def test_delete_admin_user_blocks_self_deletion():
    admin_id = uuid.uuid4()
    mock_admin = User(
        id=admin_id,
        email="admin@learny-labs.com",
        role=OrgUserRole.SUPER_ADMIN,
        is_active=True
    )

    mock_db = AsyncMock()
    user_res = MagicMock()
    user_res.scalars.return_value.first.return_value = mock_admin
    mock_db.execute.return_value = user_res

    with pytest.raises(HTTPException) as exc_info:
        await delete_admin_user(
            db=mock_db,
            user_id=admin_id,
            current_admin_id=admin_id
        )
    assert exc_info.value.status_code == 400
    assert "Cannot delete your own administrator account" in exc_info.value.detail


@pytest.mark.asyncio
async def test_get_admin_user_details_success():
    target_user_id = uuid.uuid4()
    mock_user = User(
        id=target_user_id,
        email="student@learny-labs.com",
        full_name="Test Student",
        pic=None,
        role=OrgUserRole.STUDENT,
        is_active=True,
        organization_id=None,
        organization=None,
        member_of_organization=None,
        connectors=[],
        learning_profile=None,
        user_persona_profile=None,
    )

    mock_db = AsyncMock()

    # User query result
    user_res = MagicMock()
    user_res.scalars.return_value.first.return_value = mock_user

    # Count / token queries results
    count_res_sessions = MagicMock()
    count_res_sessions.scalar.return_value = 5

    count_res_projects = MagicMock()
    count_res_projects.scalar.return_value = 2

    count_res_quizzes = MagicMock()
    count_res_quizzes.scalar.return_value = 3

    tokens_res = MagicMock()
    tokens_res.scalar.return_value = 1200

    tokens_total_res = MagicMock()
    tokens_total_res.scalar.return_value = 8500

    session_tokens_res = MagicMock()
    session_tokens_res.scalar.return_value = 5000

    mock_db.execute.side_effect = [
        user_res,
        count_res_sessions,
        count_res_projects,
        count_res_quizzes,
        tokens_res,
        tokens_total_res,
        session_tokens_res,
    ]

    details = await get_admin_user_details(db=mock_db, user_id=target_user_id)
    assert details.id == target_user_id
    assert details.email == "student@learny-labs.com"
    assert details.sessions_count == 5
    assert details.projects_count == 2
    assert details.quizzes_count == 3
    assert details.daily_tokens_consumed_today == 1200
    assert details.total_tokens_consumed == 8500


@pytest.mark.asyncio
async def test_get_admin_user_details_with_persona_and_learning_profile():
    from app.models.user_learning_profile import UserLearningProfile
    from app.models.user_persona_profile import UserPersonaProfile
    from app.common.enums import LearningStyle, PreferredPace, CommunicationStyle

    target_user_id = uuid.uuid4()
    mock_lp = UserLearningProfile(
        id=uuid.uuid4(),
        user_id=target_user_id,
        learning_style=LearningStyle.VISUAL,
        preferred_pace=PreferredPace.FAST,
    )
    mock_pp = UserPersonaProfile(
        id=uuid.uuid4(),
        user_id=target_user_id,
        communication_style=CommunicationStyle.DETAILED,
    )
    mock_user = User(
        id=target_user_id,
        email="student@learny-labs.com",
        full_name="Test Student",
        pic=None,
        role=OrgUserRole.STUDENT,
        is_active=True,
        organization_id=None,
        organization=None,
        member_of_organization=None,
        connectors=[],
        learning_profile=mock_lp,
        user_persona_profile=mock_pp,
    )

    mock_db = AsyncMock()
    user_res = MagicMock()
    user_res.scalars.return_value.first.return_value = mock_user

    count_res = MagicMock()
    count_res.scalar.return_value = 0

    tokens_res = MagicMock()
    tokens_res.scalar.return_value = 0

    mock_db.execute.side_effect = [
        user_res,
        count_res,
        count_res,
        count_res,
        tokens_res,
        tokens_res,
        tokens_res,
    ]

    details = await get_admin_user_details(db=mock_db, user_id=target_user_id)
    assert details.id == target_user_id
    assert details.learning_style == "visual"
    assert details.preferred_pace == "fast"
    assert details.teaching_approach == "detailed"
    assert details.total_tokens_consumed == 0

