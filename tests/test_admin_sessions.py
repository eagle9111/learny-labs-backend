import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from app.models.session import Session
from app.models.user import User
from app.models.project import Project
from app.models.session_report import SessionReport
from app.models.session_transcript import SessionTranscript
from app.common.enums import OrgUserRole
from app.shared.services.admin_session_service import (
    list_admin_sessions,
    get_admin_session_details,
)


@pytest.mark.asyncio
async def test_list_admin_sessions():
    mock_db = AsyncMock()
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()
    project_id = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="student@learny.com",
        full_name="Alice Student",
        role=OrgUserRole.STUDENT,
        is_active=True,
    )
    mock_user.member_of_organization = None
    mock_user.organization = None

    mock_project = Project(
        id=project_id,
        name="Physics 101",
    )

    mock_report = SessionReport(
        session_id=session_id,
        quiz_total=5,
        quiz_correct=4,
    )

    mock_session = Session(
        id=session_id,
        user_id=user_id,
        project_id=project_id,
        name="Newton's Laws",
        learning_goal="Understand basic mechanics",
        input_tokens=1500,
        output_tokens=300,
        time_consumed_minutes=12.5,
        max_time_minutes=15,
        auto_ping_count=1,
        user=mock_user,
        project=mock_project,
        report=mock_report,
    )

    totals_res = MagicMock()
    totals_res.one.return_value = (1800, 12.5)

    blocked_res = MagicMock()
    blocked_res.scalar.return_value = 0

    count_res = MagicMock()
    count_res.scalar.return_value = 1

    sessions_res = MagicMock()
    sessions_res.scalars.return_value.all.return_value = [mock_session]

    tc_res = MagicMock()
    tc_res.all.return_value = [(session_id, 8)]

    mock_db.execute.side_effect = [
        totals_res,
        blocked_res,
        count_res,
        sessions_res,
        tc_res,
    ]

    res = await list_admin_sessions(db=mock_db, page=1, page_size=15)
    assert res.total == 1
    assert res.total_tokens_consumed == 1800
    assert res.total_study_minutes == 12.5
    assert res.blocked_sessions_count == 0
    assert len(res.items) == 1
    assert res.items[0].name == "Newton's Laws"
    assert res.items[0].user_email == "student@learny.com"
    assert res.items[0].input_tokens == 1500
    assert res.items[0].output_tokens == 300
    assert res.items[0].total_tokens == 1800
    assert res.items[0].has_report is True
    assert res.items[0].mastery_score == 80.0
    assert res.items[0].transcripts_count == 8


@pytest.mark.asyncio
async def test_get_admin_session_details():
    mock_db = AsyncMock()
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()

    mock_user = User(
        id=user_id,
        email="owner@test.com",
        full_name="Bob Owner",
        role=OrgUserRole.ORG_OWNER,
        is_active=True,
    )
    mock_user.member_of_organization = None
    mock_user.organization = None

    mock_report = SessionReport(
        session_id=session_id,
        key_takeaways="Great progress on core concepts",
        suggested_next_steps="Practice problem set #2",
        quiz_total=10,
        quiz_correct=9,
    )

    t1 = SessionTranscript(
        id=uuid.uuid4(),
        session_id=session_id,
        sender="user",
        text="What is inertia?",
    )
    t2 = SessionTranscript(
        id=uuid.uuid4(),
        session_id=session_id,
        sender="ai",
        text="Inertia is the resistance of any physical object to any change in its velocity.",
    )

    mock_session = Session(
        id=session_id,
        user_id=user_id,
        project_id=None,
        name="Inertia Deep Dive",
        learning_goal="Master inertia definitions",
        input_tokens=2000,
        output_tokens=500,
        time_consumed_minutes=14.0,
        user=mock_user,
        project=None,
        report=mock_report,
        transcripts=[t1, t2],
        board_notes=[],
    )

    session_res = MagicMock()
    session_res.scalars.return_value.first.return_value = mock_session
    mock_db.execute.return_value = session_res

    res = await get_admin_session_details(db=mock_db, session_id=session_id)
    assert res.id == session_id
    assert res.name == "Inertia Deep Dive"
    assert res.total_tokens == 2500
    assert res.has_report is True
    assert res.mastery_score == 90.0
    assert res.report_summary == "Great progress on core concepts"
    assert len(res.recent_transcripts) == 2
    assert res.recent_transcripts[0].role == "user"


@pytest.mark.asyncio
async def test_toggle_admin_session_flag():
    from app.shared.services.admin_session_service import toggle_admin_session_flag

    mock_db = AsyncMock()
    session_id = uuid.uuid4()

    mock_session = Session(
        id=session_id,
        user_id=uuid.uuid4(),
        name="Test Flag Toggle",
        learning_goal="Test",
        is_flagged=False,
        flag_reason=None,
        flagged_at=None,
    )

    session_res = MagicMock()
    session_res.scalars.return_value.first.return_value = mock_session
    mock_db.execute.return_value = session_res

    # 1. Toggle to True (banned/flagged)
    res = await toggle_admin_session_flag(mock_db, session_id, reason="admin_manual_ban")
    assert res.is_flagged is True
    assert res.flag_reason == "admin_manual_ban"
    assert res.flagged_at is not None

    # 2. Toggle to False (unbanned/unflagged)
    res2 = await toggle_admin_session_flag(mock_db, session_id)
    assert res2.is_flagged is False
    assert res2.flag_reason is None
    assert res2.flagged_at is None


@pytest.mark.asyncio
async def test_list_admin_sessions_with_blocked_filter():
    from app.common.enums import AdminSessionStatusFilter

    mock_db = AsyncMock()
    user_id = uuid.uuid4()
    session_id = uuid.uuid4()

    mock_session = Session(
        id=session_id,
        user_id=user_id,
        name="Blocked Session",
        learning_goal="Test blocked",
        input_tokens=500,
        output_tokens=100,
        time_consumed_minutes=5.0,
        is_flagged=True,
        flag_reason="abuse_token_rate",
        user=None,
        project=None,
        report=None,
    )

    totals_res = MagicMock()
    totals_res.one.return_value = (600, 5.0)

    blocked_res = MagicMock()
    blocked_res.scalar.return_value = 1

    count_res = MagicMock()
    count_res.scalar.return_value = 1

    sessions_res = MagicMock()
    sessions_res.scalars.return_value.all.return_value = [mock_session]

    tc_res = MagicMock()
    tc_res.all.return_value = []

    mock_db.execute.side_effect = [
        totals_res,
        blocked_res,
        count_res,
        sessions_res,
        tc_res,
    ]

    res = await list_admin_sessions(
        db=mock_db,
        status=AdminSessionStatusFilter.BLOCKED,
        page=1,
        page_size=15,
    )
    assert res.total == 1
    assert res.blocked_sessions_count == 1
    assert len(res.items) == 1
    assert res.items[0].is_flagged is True
    assert res.items[0].flag_reason == "abuse_token_rate"
