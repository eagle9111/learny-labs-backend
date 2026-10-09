import pytest
import uuid
from unittest.mock import MagicMock, AsyncMock
from google.genai import types
from app.agents.classroom_agent.services.hydration.history_builder import build_history_contents

@pytest.mark.asyncio
async def test_build_history_contents_appends_prompt_after_model_role():
    session_id = str(uuid.uuid4())
    mock_db = MagicMock()

    # Mock summary -> None
    mock_db.execute.return_value.scalars.return_value.first.return_value = None
    # Mock board items -> []
    mock_db.execute.return_value.scalars.return_value.all.side_effect = [
        [], # Board items
        [
            MagicMock(sender="user", text="Hello"),
            MagicMock(sender="ai", text="Hi there!")
        ] # Transcripts
    ]

    contents = await build_history_contents(mock_db, session_id, "[SYSTEM EVENT: Idle ping]")
    assert len(contents) > 0
    assert contents[-1].role == "user"
    assert "[SYSTEM EVENT: Idle ping]" in contents[-1].parts[-1].text

@pytest.mark.asyncio
async def test_build_history_contents_empty_history():
    session_id = str(uuid.uuid4())
    mock_db = MagicMock()
    mock_db.execute.return_value.scalars.return_value.first.return_value = None
    mock_db.execute.return_value.scalars.return_value.all.side_effect = [[], []]

    contents = await build_history_contents(mock_db, session_id, "Hello world")
    assert len(contents) == 1
    assert contents[0].role == "user"
    assert "<student_input>Hello world</student_input>" in contents[0].parts[0].text


def test_preserve_formulas_and_truncate_older_turn():
    from app.agents.classroom_agent.services.hydration.history_builder import preserve_formulas_and_truncate_older_turn

    # Scenario 1: Older turn with no formulas, excessively long
    plain_text = "This is a very long text explaining introductory concepts. " * 20
    truncated = preserve_formulas_and_truncate_older_turn(plain_text, max_chars=100)
    assert len(truncated) <= 120
    assert truncated.endswith("…")

    # Scenario 2: Older turn with LaTeX derivations
    math_text = (
        "Let's review the derivation of kinetic energy in detail. "
        "First we know work is force times distance. " * 10 +
        "Here is the fundamental equation: $$E_k = \\frac{1}{2}mv^2$$. "
        "Also note that $v = at$ and distance is $s = \\frac{1}{2}at^2$. "
        "This completes our analysis of the system."
    )
    result = preserve_formulas_and_truncate_older_turn(math_text, max_chars=150)
    assert "$$E_k = \\frac{1}{2}mv^2$$" in result
    assert "$v = at$" in result
    assert "$s = \\frac{1}{2}at^2$" in result
    assert "[Key Derivations]:" in result


@pytest.mark.asyncio
async def test_build_history_contents_keeps_last_tutor_turn_in_full():
    from app.agents.classroom_agent.services.hydration.history_builder import build_history_contents

    session_id = str(uuid.uuid4())
    mock_db = AsyncMock()
    exec_result_mem = MagicMock()
    exec_result_mem.scalars.return_value.first.return_value = None

    exec_result_board = MagicMock()
    exec_result_board.scalars.return_value.all.return_value = []

    old_ai_turn = "Introductory lecture padding. " * 100 + " Formula: $$x = 42$$."
    last_ai_turn = "This is the very last tutor turn that must be retained completely with all its words intact. " * 10

    # The DB query uses .order_by(desc()), returning newest first
    exec_result_tx = MagicMock()
    exec_result_tx.scalars.return_value.all.return_value = [
        MagicMock(sender="ai", text=last_ai_turn),
        MagicMock(sender="user", text="What is next?"),
        MagicMock(sender="ai", text=old_ai_turn),
        MagicMock(sender="user", text="Tell me something old"),
    ]
    mock_db.execute.side_effect = [exec_result_mem, exec_result_board, exec_result_tx]

    contents = await build_history_contents(mock_db, session_id, "I have a question")

    # Check that model parts are in history
    model_turns = [c for c in contents if c.role == "model"]
    assert len(model_turns) == 2

    # Old tutor turn must be truncated but retain formula
    old_turn_content = model_turns[0].parts[0].text
    assert "$$x = 42$$" in old_turn_content
    assert len(old_turn_content) < len(old_ai_turn)

    # Last tutor turn must be preserved in full!
    last_turn_content = model_turns[1].parts[0].text
    assert last_turn_content == last_ai_turn.strip()
