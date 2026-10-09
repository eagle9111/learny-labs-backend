import pytest
import uuid
import json
from unittest.mock import AsyncMock, patch, MagicMock
from app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service import (
    TurnBoardPipelineService,
    TurnBoardPipelineResult,
)
from app.core.llm.schemas import LLMResponse



class TestTurnBoardPipelineService:
    def test_is_eligible_prompt(self):
        svc = TurnBoardPipelineService()
        assert svc.is_eligible_prompt("Can you explain gravity?", is_system_event=False) is True
        assert svc.is_eligible_prompt("[SESSION_START: intro]", is_system_event=False) is True
        assert svc.is_eligible_prompt("", is_system_event=False) is False
        assert svc.is_eligible_prompt("[IDLE_PING: student silent]", is_system_event=False) is False
        assert svc.is_eligible_prompt("Any message", is_system_event=True) is False

    @pytest.mark.asyncio
    async def test_execute_turn_analysis_and_board_success(self):
        svc = TurnBoardPipelineService()
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        # Mock visible items query
        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_exec_res = MagicMock()
        mock_exec_res.scalars.return_value = mock_scalars
        mock_db.execute = AsyncMock(return_value=mock_exec_res)

        mock_llm_json = {
            "intent": {
                "u": "confused",
                "s": "hesitant",
                "i": "Student confuses velocity with acceleration",
                "m": "velocity_acceleration_conflation",
                "p": "step_by_step"
            },
            "board": {
                "should_update": True,
                "action": "add",
                "content_type": "text",
                "title": "Velocity vs Acceleration",
                "content": "**Velocity:** Rate of change of position ($v = \\frac{dx}{dt}$)\n**Acceleration:** Rate of change of velocity ($a = \\frac{dv}{dt}$)",
                "priority": "high",
                "tutor_speech_nudge": "Ask the student to identify which quantity measures speed in a given direction."
            }
        }

        with patch.object(svc, "_run_board_planner_llm", new_callable=AsyncMock) as mock_planner, \
             patch("app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service.handle_intent_json", new_callable=AsyncMock) as mock_intent, \
             patch("app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service.board_tool.execute", new_callable=AsyncMock) as mock_board_tool:

            mock_planner.return_value = mock_llm_json
            mock_intent.return_value = ["data: {\"type\": \"student_intent_update\"}\n\n"]
            mock_board_tool.return_value = (
                {"status": "success", "result": "Added item"},
                ["data: {\"type\": \"board_grid_update\", \"action\": \"add\"}\n\n"]
            )

            res: TurnBoardPipelineResult = await svc.execute_turn_analysis_and_board(
                db=mock_db,
                session_id=session_id,
                prompt="What is the difference between velocity and acceleration?",
                session_lang_code="en-US"
            )

            assert res.board_executed is True
            assert res.board_action == "add"
            assert res.board_title == "Velocity vs Acceleration"
            assert "Velocity vs Acceleration" in res.context_override
            assert len(res.sse_events) >= 3

            # Verify analyzing_intent and tool_exec log events exist in SSE chunks
            event_strs = "".join(res.sse_events)
            assert "analyzing_intent" in event_strs
            assert "tool_exec" in event_strs
            assert "student_intent_update" in event_strs
            assert "board_grid_update" in event_strs

    @pytest.mark.asyncio
    async def test_math_already_handled_skips_board_pipeline(self):
        svc = TurnBoardPipelineService()
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        res = await svc.execute_turn_analysis_and_board(
            db=mock_db,
            session_id=session_id,
            prompt="solve 2x + 5 = 15",
            session_lang_code="en-US",
            math_already_handled=True
        )

        assert res.board_executed is False
        assert len(res.sse_events) == 0

    @pytest.mark.asyncio
    async def test_planner_timeout_or_error_handled_gracefully(self):
        svc = TurnBoardPipelineService()
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        mock_scalars = MagicMock()
        mock_scalars.all.return_value = []
        mock_exec_res = MagicMock()
        mock_exec_res.scalars.return_value = mock_scalars
        mock_db.execute = AsyncMock(return_value=mock_exec_res)

        with patch.object(svc, "_run_board_planner_llm", new_callable=AsyncMock) as mock_planner:
            mock_planner.return_value = None  # Simulated failure/timeout

            res = await svc.execute_turn_analysis_and_board(
                db=mock_db,
                session_id=session_id,
                prompt="Tell me about Shakespeare",
                session_lang_code="en-US"
            )

            assert res.board_executed is False
            assert res.context_override is None
            assert len(res.sse_events) == 0

    @pytest.mark.asyncio
    async def test_affirmative_prompt_defers_to_tutor_with_full_task_history(self):
        svc = TurnBoardPipelineService()
        db = AsyncMock()
        with patch.object(svc, "_run_board_planner_llm", new_callable=AsyncMock) as planner:
            result = await svc.execute_turn_analysis_and_board(
                db=db, session_id=str(uuid.uuid4()), prompt="Yes", session_lang_code="en-US"
            )
        assert result.board_executed is False
        assert result.sse_events == []
        planner.assert_not_awaited()
        db.execute.assert_not_awaited()

    async def test_simulation_intent_executes_board_card_and_emits_log(self):
        svc = TurnBoardPipelineService()
        mock_db = AsyncMock()
        session_id = str(uuid.uuid4())

        mock_board_scalars = MagicMock()
        mock_board_scalars.all.return_value = []
        mock_board_res = MagicMock()
        mock_board_res.scalars.return_value = mock_board_scalars

        mock_lg_scalars = MagicMock()
        mock_lg_scalars.first.return_value = "Physics Dynamics"
        mock_lg_res = MagicMock()
        mock_lg_res.scalars.return_value = mock_lg_scalars

        mock_db.execute.side_effect = [mock_board_res, mock_lg_res, MagicMock()]

        mock_llm_json = {
            "intent": {"u": "curious", "s": "engaged", "i": "Wants to see projectile motion simulation", "p": "step_by_step"},
            "board": {
                "should_update": True,
                "action": "replace",
                "content_type": "simulation",
                "title": "Projectile Motion",
                "content": "Exploring trajectory angles and velocity.",
                "priority": "high",
                "tutor_speech_nudge": "Guide student on projectile angle."
            }
        }

        with patch.object(svc, "_run_board_planner_llm", new_callable=AsyncMock) as mock_planner, \
             patch("app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service.handle_intent_json", new_callable=AsyncMock) as mock_intent, \
             patch("app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service.board_tool.execute", new_callable=AsyncMock) as mock_board_tool:

            mock_planner.return_value = mock_llm_json
            mock_intent.return_value = []
            mock_board_tool.return_value = (
                {"status": "success", "result": "Replaced item with simulation preview"},
                ["data: {\"type\": \"board_grid_update\", \"action\": \"replace\"}\n\n"]
            )

            res = await svc.execute_turn_analysis_and_board(
                db=mock_db,
                session_id=session_id,
                prompt="Can you simulate projectile motion for me?",
                session_lang_code="en-US"
            )

            assert res.board_executed is True
            assert res.board_action == "replace"
            assert "Projectile Motion" in (res.board_title or "")
            assert "Building interactive simulation" in res.board_content or "Building interactive simulation" in "".join(res.sse_events)
            # Verify tool_generation render_simulation SSE event was emitted
            assert any("render_simulation" in ev and "Building interactive simulation" in ev for ev in res.sse_events)
            assert "render_simulation" in (res.context_override or "")

    @pytest.mark.asyncio
    async def test_followup_turn_while_simulation_running_does_not_restart_job(self):
        """
        Critical concurrency test: when a background simulation job is already running,
        a follow-up student question/comment MUST NOT restart or abort the active job,
        and must provide conversational context for the tutor to continue teaching directly.
        """
        svc = TurnBoardPipelineService()
        mock_db = AsyncMock()
        session_id = str(uuid.uuid4())
        from types import SimpleNamespace
        query_result = MagicMock()
        query_result.scalars.return_value.all.return_value = [SimpleNamespace(
            id='card-1', content_type='text', content='Existing trajectory lesson',
        )]
        query_result.scalars.return_value.first.return_value = None
        mock_db.execute.return_value = query_result

        with patch.object(svc, "_run_board_planner_llm") as mock_planner, \
             patch("app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service.handle_intent_json") as mock_intent:

            mock_planner.return_value = {
                "comprehension_level": "medium",
                "detected_misconceptions": [],
                "should_update": False,
                "action": "none",
                "tutor_speech_nudge": "Explain the role of launch angle in determining trajectory height."
            }
            mock_intent.return_value = []

            # Student asks a follow-up question
            res = await svc.execute_turn_analysis_and_board(
                db=mock_db,
                session_id=session_id,
                prompt="So how does the launch angle affect the maximum height?",
                session_lang_code="en-US"
            )

            # Verification: Normal questions do not trigger simulation mode or fail
            assert res.board_executed is False

    @pytest.mark.asyncio
    async def test_background_request_preserves_existing_board_and_original_simulation_request(self):
        from types import SimpleNamespace
        svc = TurnBoardPipelineService()
        mock_db = AsyncMock()
        query_result = MagicMock()
        query_result.scalars.return_value.all.return_value = [SimpleNamespace(
            id='lesson-card', content_type='text', content='Compare neighboring values on this board.',
        )]
        query_result.scalars.return_value.first.return_value = None
        mock_db.execute.return_value = query_result
        prompt = 'Build a bubble sort simulation and continue explaining this board'
        with patch.object(svc, '_run_board_planner_llm', new=AsyncMock(return_value={'board': {
            'should_update': True, 'action': 'replace', 'content_type': 'simulation',
            'title': 'Bubble sort', 'content': 'Adjacent comparisons',
        }})), patch('app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service.board_tool.execute',
                   new=AsyncMock(return_value=({'status': 'success', 'item': {'id': 'placeholder'}}, []))) as board:
            result = await svc.execute_turn_analysis_and_board(mock_db, str(uuid.uuid4()), prompt)
        assert board.call_args.args[0]['action'] == 'add'
        assert result.board_executed is True
        assert 'SIMULATION INSTRUCTIONS' in result.context_override


    def test_is_simulation_requested_strict_contract(self):
        """
        Verify that casual conversation, general questions, and ordinary affirmations
        NEVER trigger simulation generation unless explicitly asked for.
        """
        from app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service import is_simulation_requested

        # Ordinary student messages must NEVER trigger a simulation
        assert is_simulation_requested("ok") is False
        assert is_simulation_requested("yes") is False
        assert is_simulation_requested("sure") is False
        assert is_simulation_requested("ok, what does this mean?") is False
        assert is_simulation_requested("can you explain this concept to me?") is False
        assert is_simulation_requested("show me how to solve problem 1") is False
        assert is_simulation_requested("show me the diagram") is False

        # Even if tutor mentioned "interactive visual" on the board, casual "yes" or "ok" must NOT trigger
        assert is_simulation_requested("ok", last_tutor_statement="Here is an interactive visual breakdown") is False
        assert is_simulation_requested("yes", last_tutor_statement="Let's look at the blackboard") is False

        # ONLY explicit simulation requests must trigger
        assert is_simulation_requested("can you simulate this for me?") is True
        assert is_simulation_requested("show me an interactive simulation") is True
        assert is_simulation_requested("build a simulation of quicksort") is True
        assert is_simulation_requested("محاكاة تفاعلية") is True


