import pytest
from uuid import uuid4
from unittest.mock import AsyncMock, MagicMock, patch
from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import QuizSubmitRequest
from app.agents.quiz_agent.services.quiz_grading_service import QuizGradingService
from app.agents.classroom_agent.tools.intent_tool import handle_intent_json


@pytest.mark.asyncio
async def test_quiz_grading_records_learner_attempt():
    mock_db = AsyncMock()
    user_id = uuid4()
    project_id = uuid4()
    quiz_id = uuid4()

    q1 = QuizQuestion(
        id=uuid4(),
        quiz_id=quiz_id,
        question_order=1,
        question_text="What is 2+2?",
        options=[{"id": "A", "text": "4"}, {"id": "B", "text": "5"}],
        correct_option_id="A",
        topic="Basic Arithmetic"
    )

    mock_quiz = ProjectQuiz(
        id=quiz_id,
        project_id=project_id,
        user_id=user_id,
        title="Mathematics",
        prompt="Math test",
        questions=[q1],
        max_questions=1,
        is_completed=False,
    )

    with patch("app.agents.quiz_agent.services.quiz_access_service.QuizAccessService.verify_project_access", new=AsyncMock()), \
         patch("app.agents.quiz_agent.services.quiz_access_service.QuizAccessService.get_user_quiz", new=AsyncMock(return_value=mock_quiz)), \
         patch("app.shared.services.mastery_engine_service.mastery_engine_service.get_or_create_concept", new=AsyncMock()) as mock_get_concept, \
         patch("app.shared.services.mastery_engine_service.mastery_engine_service.record_attempt", new=AsyncMock()) as mock_record:

        mock_concept = MagicMock()
        mock_concept.id = uuid4()
        mock_get_concept.return_value = mock_concept

        sub = QuizSubmitRequest(answers={str(q1.id): "A"}, seconds_elapsed=30)
        res = await QuizGradingService.submit_quiz_answers(mock_db, project_id, quiz_id, user_id, sub)

        assert res.score == 1
        assert mock_get_concept.called
        assert mock_record.called
        # Verify it recorded correct=True
        call_kwargs = mock_record.call_args[1]
        assert call_kwargs["is_correct"] is True
        assert call_kwargs["user_id"] == user_id


@pytest.mark.asyncio
async def test_intent_handler_records_learner_attempt_and_misconception():
    mock_db = AsyncMock()
    session_id = str(uuid4())
    user_id = uuid4()

    mock_session = MagicMock()
    mock_session.user_id = user_id
    mock_session.name = "Calculus Derivatives"

    mock_scalars = MagicMock()
    mock_scalars.first.return_value = mock_session
    mock_res = MagicMock()
    mock_res.scalars.return_value = mock_scalars
    mock_db.execute.return_value = mock_res

    intent_data = {
        "u": "struggling",
        "s": "confused",
        "i": "Confused derivative of constant with zero",
        "m": "Derivative of constant equals the constant",
        "p": "step_by_step"
    }

    with patch("app.shared.services.mastery_engine_service.mastery_engine_service.get_or_create_concept", new=AsyncMock()) as mock_get_concept, \
         patch("app.shared.services.mastery_engine_service.mastery_engine_service.record_attempt", new=AsyncMock()) as mock_record_attempt, \
         patch("app.shared.services.mastery_engine_service.mastery_engine_service.record_misconception", new=AsyncMock()) as mock_record_misc:

        mock_concept = MagicMock()
        mock_concept.id = uuid4()
        mock_get_concept.return_value = mock_concept

        sse_events = await handle_intent_json(intent_data, mock_db, session_id)

        assert len(sse_events) == 1
        assert "student_intent_update" in sse_events[0]
        assert mock_record_attempt.called
        call_kwargs = mock_record_attempt.call_args[1]
        assert call_kwargs["is_correct"] is False  # struggling -> False
        assert mock_record_misc.called
        misc_kwargs = mock_record_misc.call_args[1]
        assert misc_kwargs["misconception_name"] == "Derivative of constant equals the constant"
