import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock, patch
from app.models.organization import Organization
from app.models.user import User
from app.common.enums import OrgUserRole, AdminOrgStatusFilter
from app.schemas.admin_organization_schema import (
    AdminOrgStatusUpdateRequest,
    AdminOrgLimitUpdateRequest,
    AdminOrgRejectRequest,
    AdminOrgStudentUpdateRequest,
)
from app.shared.services.admin_organization_service import (
    list_admin_organizations,
    get_admin_organization_details,
    toggle_admin_organization_status,
    update_admin_organization_limit,
    approve_admin_organization,
    reject_admin_organization,
    update_admin_org_student,
    delete_admin_org_student,
)


@pytest.mark.asyncio
async def test_list_admin_organizations():
    mock_db = AsyncMock()
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="owner@org.com",
        full_name="Org Owner",
        role=OrgUserRole.ORG_OWNER,
        is_active=True,
    )
    mock_org = Organization(
        id=org_id,
        user_id=user_id,
        org_name="Tech University",
        org_email_slug="techuni",
        verification_email="contact@techuni.edu",
        is_verified=True,
        is_rejected=False,
        max_students=50,
        user=mock_user,
    )

    active_res = MagicMock()
    active_res.scalar.return_value = 1

    not_activated_res = MagicMock()
    not_activated_res.scalar.return_value = 0

    count_res = MagicMock()
    count_res.scalar.return_value = 1

    orgs_res = MagicMock()
    orgs_res.scalars.return_value.all.return_value = [mock_org]

    sc_res = MagicMock()
    sc_res.all.return_value = [(org_id, 12)]

    mock_db.execute.side_effect = [
        active_res,
        not_activated_res,
        count_res,
        orgs_res,
        sc_res,
    ]

    res = await list_admin_organizations(db=mock_db, status_filter=AdminOrgStatusFilter.ALL)
    assert res.total == 1
    assert res.active_count == 1
    assert res.not_activated_count == 0
    assert len(res.items) == 1
    assert res.items[0].org_name == "Tech University"
    assert res.items[0].students_count == 12
    assert res.items[0].is_active is True


@pytest.mark.asyncio
async def test_reject_admin_organization_marks_rejected():
    mock_db = AsyncMock()
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="owner@org.com",
        role=OrgUserRole.ORG_OWNER,
        is_active=False,
    )
    mock_org = Organization(
        id=org_id,
        user_id=user_id,
        org_name="Pending University",
        org_email_slug="pendinguni",
        verification_email="contact@pendinguni.edu",
        is_verified=False,
        is_rejected=False,
        max_students=50,
        user=mock_user,
    )

    org_res = MagicMock()
    org_res.scalars.return_value.first.return_value = mock_org
    mock_db.execute.return_value = org_res

    with patch("app.shared.services.admin_organization_service.send_organization_rejection_email", new_callable=AsyncMock) as mock_email:
        res = await reject_admin_organization(
            db=mock_db,
            org_id=org_id,
            reason="Incomplete application",
            current_admin_id=uuid.uuid4(),
        )
        assert res["id"] == str(org_id)
        assert mock_org.is_rejected is True
        assert mock_org.is_verified is False
        assert mock_org.rejection_reason == "Incomplete application"
        assert mock_org.rejected_at is not None
        mock_email.assert_awaited_once_with(
            to_email="contact@pendinguni.edu",
            org_name="Pending University",
            reason="Incomplete application",
        )


@pytest.mark.asyncio
async def test_approve_admin_organization():
    mock_db = AsyncMock()
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="owner@org.com",
        full_name="Org Owner",
        role=OrgUserRole.ORG_OWNER,
        is_active=False,
    )
    mock_org = Organization(
        id=org_id,
        user_id=user_id,
        org_name="Pending University",
        org_email_slug="pendinguni",
        verification_email="contact@pendinguni.edu",
        is_verified=False,
        max_students=50,
        user=mock_user,
    )

    org_res = MagicMock()
    org_res.scalars.return_value.first.return_value = mock_org

    sc_res = MagicMock()
    sc_res.scalar.return_value = 0

    mock_db.execute.side_effect = [
        org_res,
        sc_res,
    ]

    with patch("app.shared.services.admin_organization_service.send_organization_approval_email", new_callable=AsyncMock) as mock_email:
        res = await approve_admin_organization(db=mock_db, org_id=org_id, current_admin_id=uuid.uuid4())
        assert res.is_verified is True
        assert mock_user.is_active is True
        mock_email.assert_awaited_once_with(
            to_email="contact@pendinguni.edu",
            org_name="Pending University",
            login_email="owner@org.com",
        )


@pytest.mark.asyncio
async def test_update_admin_organization_limit():
    mock_db = AsyncMock()
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()

    mock_user = User(id=user_id, email="owner@org.com", is_active=True)
    mock_org = Organization(
        id=org_id,
        user_id=user_id,
        org_name="Capacity Org",
        org_email_slug="caporg",
        verification_email="contact@caporg.com",
        is_verified=True,
        max_students=50,
        user=mock_user,
    )

    org_res = MagicMock()
    org_res.scalars.return_value.first.return_value = mock_org

    sc_res = MagicMock()
    sc_res.scalar.return_value = 25

    mock_db.execute.side_effect = [
        org_res,
        sc_res,
    ]

    res = await update_admin_organization_limit(
        db=mock_db, org_id=org_id, max_students=150, current_admin_id=uuid.uuid4()
    )
    assert res.max_students == 150
    assert mock_org.max_students == 150
