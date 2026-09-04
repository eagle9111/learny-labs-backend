import pytest
from pydantic import ValidationError
from app.schemas.session import SessionCreate, SessionUpdate


def test_session_create_valid():
    session = SessionCreate(
        name="Valid Session Name",
        max_time_minutes=30,
        learning_goal="Understand basic matrix transformation and eigenvalues"
    )
    assert session.name == "Valid Session Name"
    assert session.max_time_minutes == 30
    assert session.learning_goal == "Understand basic matrix transformation and eigenvalues"


def test_session_create_name_boundary():
    # Exactly 100 characters should pass
    exact_100 = "a" * 100
    session = SessionCreate(
        name=exact_100,
        max_time_minutes=15,
        learning_goal="Valid goal"
    )
    assert len(session.name) == 100

    # 101 characters should fail
    with pytest.raises(ValidationError):
        SessionCreate(
            name="a" * 101,
            max_time_minutes=15,
            learning_goal="Valid goal"
        )


def test_session_create_empty_name_fails():
    with pytest.raises(ValidationError):
        SessionCreate(
            name="   ",
            max_time_minutes=15,
            learning_goal="Valid goal"
        )


def test_session_create_time_limits():
    # Min is 15
    with pytest.raises(ValidationError):
        SessionCreate(
            name="Valid Name",
            max_time_minutes=14,
            learning_goal="Valid goal"
        )

    # Max is 60
    with pytest.raises(ValidationError):
        SessionCreate(
            name="Valid Name",
            max_time_minutes=61,
            learning_goal="Valid goal"
        )

    # 15 and 60 are valid
    s15 = SessionCreate(name="Min Session", max_time_minutes=15, learning_goal="Valid goal")
    assert s15.max_time_minutes == 15
    s60 = SessionCreate(name="Max Session", max_time_minutes=60, learning_goal="Valid goal")
    assert s60.max_time_minutes == 60


def test_session_create_learning_goal_boundary():
    # Exactly 1000 characters should pass
    exact_1000 = "g" * 1000
    session = SessionCreate(
        name="Valid Name",
        max_time_minutes=20,
        learning_goal=exact_1000
    )
    assert len(session.learning_goal) == 1000

    # 1001 characters should fail
    with pytest.raises(ValidationError):
        SessionCreate(
            name="Valid Name",
            max_time_minutes=20,
            learning_goal="g" * 1001
        )


def test_session_create_script_injection_blocked():
    with pytest.raises(ValidationError):
        SessionCreate(
            name="<script>alert('xss')</script>",
            max_time_minutes=15,
            learning_goal="Valid goal"
        )

    with pytest.raises(ValidationError):
        SessionCreate(
            name="Valid Name",
            max_time_minutes=15,
            learning_goal="javascript:alert(1)"
        )


def test_session_update_limits():
    # Valid name update
    update = SessionUpdate(name="Renamed Session")
    assert update.name == "Renamed Session"

    # Name > 100 chars fails
    with pytest.raises(ValidationError):
        SessionUpdate(name="u" * 101)

    # Script tag in update fails
    with pytest.raises(ValidationError):
        SessionUpdate(name="<script>evil()</script>")
