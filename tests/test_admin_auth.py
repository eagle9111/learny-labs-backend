import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from fastapi import HTTPException
from app.common.enums import OrgUserRole, Provider
from app.models.user import User
from app.models.user_connector import UserConnector
from app.security.dependencies import get_current_admin_user
from app.shared.services.admin_auth_service import (
    authenticate_admin_user,
    seed_default_admin_if_empty,
)
from app.shared.services.auth_service import get_password_hash


@pytest.mark.asyncio
async def test_admin_dependency_blocks_student():
    student_user = User(
        email="student@learny-labs.com",
        role=OrgUserRole.STUDENT,
        is_active=True
    )
    with pytest.raises(HTTPException) as exc_info:
        await get_current_admin_user(current_user=student_user)
    assert exc_info.value.status_code == 403
    assert "Superadmin privileges required" in exc_info.value.detail


@pytest.mark.asyncio
async def test_admin_dependency_blocks_org_owner():
    org_owner = User(
        email="owner@learny-labs.com",
        role=OrgUserRole.ORG_OWNER,
        is_active=True
    )
    with pytest.raises(HTTPException) as exc_info:
        await get_current_admin_user(current_user=org_owner)
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_admin_dependency_allows_super_admin():
    admin_user = User(
        email="admin@learny-labs.com",
        role=OrgUserRole.SUPER_ADMIN,
        is_active=True
    )
    res = await get_current_admin_user(current_user=admin_user)
    assert res.email == "admin@learny-labs.com"
    assert res.role == OrgUserRole.SUPER_ADMIN


@pytest.mark.asyncio
async def test_authenticate_admin_user_success():
    plain_password = "SecretAdminPassword123!"
    hashed = get_password_hash(plain_password)
    
    mock_admin = User(
        email="admin@learny-labs.com",
        role=OrgUserRole.SUPER_ADMIN,
        is_active=True
    )
    mock_connector = UserConnector(
        user_id=mock_admin.id,
        provider=Provider.JWT,
        provider_id="admin@learny-labs.com",
        password_hash=hashed
    )

    mock_db = AsyncMock()
    
    # Mock user query result
    user_result = MagicMock()
    user_result.scalars.return_value.first.return_value = mock_admin

    # Mock connector query result
    conn_result = MagicMock()
    conn_result.scalars.return_value.first.return_value = mock_connector

    mock_db.execute.side_effect = [user_result, conn_result]

    user, access_token, refresh_token = await authenticate_admin_user(
        "admin@learny-labs.com", plain_password, mock_db
    )
    assert user.email == "admin@learny-labs.com"
    assert access_token is not None
    assert refresh_token is not None


@pytest.mark.asyncio
async def test_authenticate_admin_rejects_non_admin():
    plain_password = "SecretPassword123!"
    hashed = get_password_hash(plain_password)

    mock_user = User(
        email="student@learny-labs.com",
        role=OrgUserRole.STUDENT,
        is_active=True
    )

    mock_db = AsyncMock()
    user_result = MagicMock()
    user_result.scalars.return_value.first.return_value = mock_user
    mock_db.execute.return_value = user_result

    with pytest.raises(HTTPException) as exc_info:
        await authenticate_admin_user("student@learny-labs.com", plain_password, mock_db)
    assert exc_info.value.status_code == 401
    assert exc_info.value.detail == "Invalid administrator credentials"


@pytest.mark.asyncio
async def test_seed_default_admin_skips_when_admin_exists():
    mock_db = AsyncMock()
    existing_admin = User(
        email="existing_admin@learny-labs.com",
        role=OrgUserRole.SUPER_ADMIN,
        is_active=True
    )
    result = MagicMock()
    result.scalars.return_value.first.return_value = existing_admin
    mock_db.execute.return_value = result

    await seed_default_admin_if_empty(mock_db)
    # db.add should not be called since an admin exists
    assert not mock_db.add.called


@pytest.mark.asyncio
async def test_seed_default_admin_creates_when_empty():
    mock_db = AsyncMock()
    
    # 1st call: check super_admin -> None
    # 2nd call: check user by email -> None
    # 3rd call: check user connector -> None
    empty_res = MagicMock()
    empty_res.scalars.return_value.first.return_value = None
    mock_db.execute.return_value = empty_res

    with patch("app.shared.services.admin_auth_service.get_settings") as mock_settings:
        mock_settings.return_value.ADMIN_EMAIL = "admin@learny-labs.com"
        mock_settings.return_value.ADMIN_PASSWORD = "TestAdminPassword123!"
        
        await seed_default_admin_if_empty(mock_db)

    # db.add should be called to add User and UserConnector
    assert mock_db.add.called
    assert mock_db.commit.called
