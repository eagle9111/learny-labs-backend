import pytest
from unittest.mock import AsyncMock, MagicMock
from app.models.user import User
from app.common.enums import OrgUserRole
from app.shared.services.admin_kpi_service import get_admin_kpis_overview


@pytest.mark.asyncio
async def test_get_admin_kpis_overview():
    mock_db = AsyncMock()

    # 7 queries: users, active_orgs, blocked_orgs, blocked_personal, sessions, mcqs, rates
    res_users = MagicMock()
    res_users.scalar.return_value = 150

    res_active_orgs = MagicMock()
    res_active_orgs.scalar.return_value = 12

    res_blocked_orgs = MagicMock()
    res_blocked_orgs.scalar.return_value = 3

    res_blocked_personal = MagicMock()
    res_blocked_personal.scalar.return_value = 5

    res_sessions = MagicMock()
    res_sessions.scalar.return_value = 420

    res_mcqs = MagicMock()
    res_mcqs.scalar.return_value = 1250

    res_rates = MagicMock()
    res_rates.one.return_value = (4.75, 48)

    mock_db.execute.side_effect = [
        res_users,
        res_active_orgs,
        res_blocked_orgs,
        res_blocked_personal,
        res_sessions,
        res_mcqs,
        res_rates,
    ]

    kpis = await get_admin_kpis_overview(mock_db)

    assert kpis.total_users == 150
    assert kpis.total_active_organizations == 12
    assert kpis.total_blocked_organizations == 3
    assert kpis.total_blocked_personal_users == 5
    assert kpis.total_sessions == 420
    assert kpis.total_mcq_generated == 1250
    assert kpis.average_user_rating == 4.75
    assert kpis.total_reviews_count == 48
