import pytest
import uuid
from unittest.mock import AsyncMock, MagicMock
from app.agents.classroom_agent.tools import update_learning_goal_executor, update_learning_goal_tool
from app.models.session import Session as SessionModel


class TestUpdateLearningGoal:
    def test_tool_declaration_schema(self):
        decl = update_learning_goal_tool.get_update_learning_goal_tool()
        assert decl.name == "update_learning_goal"
        assert decl.parameters is not None
        assert decl.parameters.properties is not None
        assert "user_confirmed" in decl.parameters.properties
        assert "new_learning_goal" in decl.parameters.properties
        assert decl.parameters.required is not None
        assert "user_confirmed" in decl.parameters.required
        assert "new_learning_goal" in decl.parameters.required

    @pytest.mark.asyncio
    async def test_rejects_without_user_confirmation(self):
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        res, sse = await update_learning_goal_executor.execute(
            {"new_learning_goal": "Master Integration by Parts", "user_confirmed": False},
            db=mock_db,
            session_id=session_id
        )

        assert res["status"] == "error"
        assert "Permission required" in res["message"]
        assert len(sse) == 0

    @pytest.mark.asyncio
    async def test_rejects_empty_learning_goal(self):
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        res, sse = await update_learning_goal_executor.execute(
            {"new_learning_goal": "   ", "user_confirmed": True},
            db=mock_db,
            session_id=session_id
        )

        assert res["status"] == "error"
        assert "non-empty learning goal is required" in res["message"]
        assert len(sse) == 0

    @pytest.mark.asyncio
    async def test_updates_learning_goal_when_user_confirms(self):
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        session_obj = SessionModel(
            id=uuid.UUID(session_id),
            user_id=uuid.uuid4(),
            name="Original Session Title",
            learning_goal="Old Learning Goal: Basic Algebra"
        )
        mock_db.get = AsyncMock(return_value=session_obj)

        mock_scalars = MagicMock()
        mock_scalars.first.return_value = None
        mock_exec_res = MagicMock()
        mock_exec_res.scalars.return_value = mock_scalars
        mock_db.execute = AsyncMock(return_value=mock_exec_res)
        mock_db.commit = AsyncMock()

        res, sse = await update_learning_goal_executor.execute(
            {"new_learning_goal": "Advanced Calculus: Taylor Series", "user_confirmed": True},
            db=mock_db,
            session_id=session_id
        )

        assert res["status"] == "success"
        assert res["new_learning_goal"] == "Advanced Calculus: Taylor Series"
        assert session_obj.learning_goal == "Advanced Calculus: Taylor Series"
        # Session title is updated synchronously!
        assert session_obj.name == "Advanced Calculus: Taylor Series"
        assert res["new_session_title"] == "Advanced Calculus: Taylor Series"
        mock_db.commit.assert_awaited_once()

        sse_str = "".join(sse)
        assert "session_goal_updated" in sse_str
        assert "session_label_updated" in sse_str
        assert "Advanced Calculus: Taylor Series" in sse_str

    @pytest.mark.asyncio
    async def test_updates_learning_goal_with_custom_title(self):
        session_id = str(uuid.uuid4())
        mock_db = AsyncMock()

        session_obj = SessionModel(
            id=uuid.UUID(session_id),
            user_id=uuid.uuid4(),
            name="Original Session Title",
            learning_goal="Math"
        )
        mock_db.get = AsyncMock(return_value=session_obj)

        mock_scalars = MagicMock()
        mock_scalars.first.return_value = None
        mock_exec_res = MagicMock()
        mock_exec_res.scalars.return_value = mock_scalars
        mock_db.execute = AsyncMock(return_value=mock_exec_res)
        mock_db.commit = AsyncMock()

        res, sse = await update_learning_goal_executor.execute(
            {
                "new_learning_goal": "Linear Equations with Fractions",
                "new_session_title": "Linear Equations",
                "user_confirmed": True
            },
            db=mock_db,
            session_id=session_id
        )

        assert res["status"] == "success"
        assert session_obj.learning_goal == "Linear Equations with Fractions"
        assert session_obj.name == "Linear Equations"
        assert res["new_session_title"] == "Linear Equations"

        sse_str = "".join(sse)
        assert "session_label_updated" in sse_str
        assert "Linear Equations" in sse_str

    def test_scope_prompt_includes_learning_goal_and_agentic_guidance(self):
        from app.agents.classroom_agent.services.pipelines.scope_pipeline_service import scope_pipeline_service

        mock_session = MagicMock()
        mock_session.learning_goal = "solving math"
        mock_project = MagicMock()

        prompt = scope_pipeline_service.build_scope_prompt(mock_project, mock_session)
        assert "Session Learning Goal: solving math" in prompt
        assert "Learny Labs teaches ANYTHING" in prompt
        assert "clarify their specific focus" in prompt
        assert "update_learning_goal" in prompt
