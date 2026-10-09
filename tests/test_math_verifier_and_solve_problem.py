"""
Tests for Math Verification Service and the solve_problem Tool Pipeline.
Validates deterministic formal algebra/calculus verification and board interception.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from google.genai import types
from app.common.enums import VerificationStatus, VerificationMethod, ProblemType
from app.shared.services.math_verifier import math_verifier_service
from app.agents.classroom_agent.tools import solve_problem_executor
from app.agents.classroom_agent.tools.tool_registry import route_tool_call


def test_math_parser_rejects_python_attributes_and_statements():
    from app.shared.services.math_verifier import _safe_parse
    for text in ("__import__('os')", 'x.__class__', '1; exit()', "open('/tmp/file')"):
        with pytest.raises(ValueError):
            _safe_parse(text)


@pytest.mark.asyncio
async def test_equation_verification_exact_and_refuted():
    # Correct root for 2x + 5 = 15
    res_correct = await math_verifier_service.verify_equation("2*x + 5 = 15", "x", 5)
    assert res_correct.status == VerificationStatus.VERIFIED
    assert res_correct.is_correct is True

    # False root
    res_false = await math_verifier_service.verify_equation("2*x + 5 = 15", "x", 7)
    assert res_false.status == VerificationStatus.REFUTED
    assert res_false.is_correct is False

    # Quadratic equation roots: x^2 - 9 = 0
    res_quad_pos = await math_verifier_service.verify_equation("x^2 - 9 = 0", "x", "3")
    assert res_quad_pos.status == VerificationStatus.VERIFIED
    res_quad_neg = await math_verifier_service.verify_equation("x^2 - 9 = 0", "x", "-3")
    assert res_quad_neg.status == VerificationStatus.VERIFIED


@pytest.mark.asyncio
async def test_calculus_derivative_and_integral_verification():
    # Derivative of x^3 + 4x^2 - 7 is 3x^2 + 8x
    res_deriv = await math_verifier_service.verify_derivative(
        function_str="x^3 + 4*x^2 - 7",
        variable="x",
        proposed_derivative_str="3*x^2 + 8*x"
    )
    assert res_deriv.status == VerificationStatus.VERIFIED
    assert res_deriv.is_correct is True

    # Wrong derivative
    res_wrong_deriv = await math_verifier_service.verify_derivative(
        function_str="x^2",
        variable="x",
        proposed_derivative_str="x"
    )
    assert res_wrong_deriv.status == VerificationStatus.REFUTED

    # Antiderivative of 6x^2 + 2x is 2x^3 + x^2
    res_int = await math_verifier_service.verify_integral(
        integrand_str="6*x^2 + 2*x",
        variable="x",
        proposed_antiderivative_str="2*x^3 + x^2"
    )
    assert res_int.status == VerificationStatus.VERIFIED
    assert res_int.is_correct is True


@pytest.mark.asyncio
async def test_symbolic_equivalence_trig_and_algebra():
    # Trig Pythagorean identity
    res_trig = await math_verifier_service.verify_equivalence(
        expr_a="sin(x)^2 + cos(x)^2",
        expr_b="1"
    )
    assert res_trig.status == VerificationStatus.VERIFIED
    assert res_trig.is_correct is True

    # Factored polynomial vs expanded
    res_poly = await math_verifier_service.verify_equivalence(
        expr_a="(x + 3)*(x - 3)",
        expr_b="x^2 - 9"
    )
    assert res_poly.status == VerificationStatus.VERIFIED
    assert res_poly.is_correct is True


@pytest.mark.asyncio
async def test_numerical_tolerance_verification():
    # Close float matches
    res_num = await math_verifier_service.verify_numerical(
        expected=3.14159265,
        candidate=3.14159,
        tolerance=1e-4
    )
    assert res_num.status == VerificationStatus.VERIFIED

    # Divergent float fails
    res_bad_num = await math_verifier_service.verify_numerical(
        expected=100.0,
        candidate=105.0,
        tolerance=0.1
    )
    assert res_bad_num.status == VerificationStatus.REFUTED


@pytest.mark.asyncio
async def test_solve_problem_executor_with_board_card():
    fn_args = {
        "problem_statement": "3*x + 12 = 27",
        "variable": "x",
        "solution_mode": "full",
        "show_on_board": True
    }

    mock_llm_response = {
        "step_1": "Given linear equation 3x + 12 = 27.",
        "step_2": "Subtract 12 from both sides: 3x = 15.",
        "step_3": "Divide both sides by 3: x = 5.",
        "step_4_final_answer": "x = 5",
        "final_expression": "5",
        "tutor_speech_nudge": "Subtracting 12 isolates 3x = 15, yielding x = 5."
    }

    with patch("app.agents.classroom_agent.tools.solve_problem_executor.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as m_llm, \
         patch("app.agents.classroom_agent.tools.board_tool.execute", new_callable=AsyncMock) as m_board, \
         patch("app.shared.services.cache_service.cache_service.set", new_callable=AsyncMock):
        
        m_llm.return_value = mock_llm_response
        m_board.return_value = ({"status": "success"}, ["data: board_grid_update\n\n"])

        res, sse_chunks = await solve_problem_executor.execute(fn_args, None, "test-session-id")

        assert res["status"] == "success"
        assert res["is_verified"] is True
        assert res["verification_status"] == VerificationStatus.VERIFIED.value
        assert res["final_expression"] == "5"
        assert "Given linear equation" in res["solution_steps"]["step_1"]
        assert len(sse_chunks) == 1

        # Confirm board_tool was called with high priority text card containing the 4 steps
        m_board.assert_called_once()
        board_call_args = m_board.call_args[0][0]
        assert board_call_args["action"] == "add"
        assert "### 🎯 Step-by-Step Resolution" in board_call_args["content"]
        assert "$$\\mathbf{5}$$" in board_call_args["content"]


@pytest.mark.asyncio
async def test_route_tool_call_routes_solve_problem():
    with patch("app.agents.classroom_agent.tools.solve_problem_executor.execute", new_callable=AsyncMock) as m_exec:
        m_exec.return_value = ({"status": "success", "solved": True}, [])

        res, msgs = await route_tool_call("solve_problem", {"problem_statement": "x^2 = 16"}, None, "session-123")
        assert res["status"] == "success"
        assert res["solved"] is True
        m_exec.assert_called_once()


@pytest.mark.asyncio
async def test_code_enforced_math_routing_before_tutor_speaks():
    from app.agents.classroom_agent.services.classroom_agent_service import classroom_agent_service

    session_id = "00000000-0000-0000-0000-000000000001"
    prompt = "Solve for x: 2x + 7 = 15"

    with patch("app.agents.classroom_agent.services.classroom_agent_service.AsyncSessionLocal") as mock_db_ctx, \
         patch("app.agents.classroom_agent.tools.solve_problem_executor.execute", new_callable=AsyncMock) as m_exec, \
         patch("app.agents.classroom_agent.services.classroom_agent_service.llm_service.stream_chat") as m_stream, \
         patch("app.agents.classroom_agent.services.classroom_agent_service.build_history_contents", new_callable=AsyncMock) as m_hist, \
         patch("app.shared.services.distributed_lock_service.distributed_lock_service.acquire") as m_lock:

        m_lock.return_value.__aenter__.return_value = True
        m_hist.return_value = [types.Content(role="user", parts=[types.Part.from_text(text=prompt)])]
        m_exec.return_value = (
            {
                "status": "success",
                "exact_ground_truth": "x = 4",
                "verification_status": "verified",
                "tutor_speech_nudge": "Guide the student through subtracting 7 then dividing by 2."
            },
            ['data: {"type": "board_item_added"}\n\n']
        )

        async def empty_stream(*args, **kwargs):
            chunk = MagicMock()
            chunk.text = "Here is how to solve it."
            chunk.tool_calls = None
            yield chunk

        m_stream.return_value = empty_stream()

        # Run stream generator
        emitted_events = []
        async for sse in classroom_agent_service.generate_classroom_stream_response(
            session_id=session_id,
            prompt=prompt,
            system_instruction="You are an expert tutor."
        ):
            emitted_events.append(sse)

        # Confirm code-enforced execution ran BEFORE tutor started streaming dialogue
        m_exec.assert_called_once()
        exec_call_args = m_exec.call_args.kwargs.get("fn_args") or m_exec.call_args[0][0]
        assert "2x + 7 = 15" in exec_call_args["problem_statement"]
        assert exec_call_args["variable"] == "x"

        # Check emitted SSE chunks include math detection log and board update
        event_str = "".join(emitted_events)
        assert "code_enforced_math_detection" in event_str
        assert "board_item_added" in event_str
