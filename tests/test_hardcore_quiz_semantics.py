import uuid
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from app.agents.quiz_agent.services.hardcore_quiz_service import HardcoreQuizService
from app.schemas.hardcore_quiz_schema import HardcoreQuizSubmitRequest
from app.models.quiz import QuizQuestion, ProjectQuiz


@pytest.mark.asyncio
async def test_hardcore_quiz_zero_results():
    """Validates that an empty submission or early quit before any answers returns zero results safely."""
    mock_db = AsyncMock()
    project_id = uuid.uuid4()
    user_id = uuid.uuid4()

    with patch("app.agents.quiz_agent.services.quiz_access_service.QuizAccessService.verify_project_access", new_callable=AsyncMock):
        empty_submission = HardcoreQuizSubmitRequest(
            answers={},
            timed_out_question_ids=[],
            unanswered_question_ids=[],
            seconds_elapsed=0,
        )

        res = await HardcoreQuizService.grade_hardcore_quiz(
            db=mock_db,
            project_id=project_id,
            user_id=user_id,
            submission=empty_submission,
        )

        assert res.score == 0
        assert res.total_questions == 0
        assert res.percentage == 0.0
        assert res.timed_out_count == 0
        assert res.results == []


@pytest.mark.asyncio
async def test_hardcore_quiz_early_quit_and_unanswered_questions():
    """
    Validates that when a student quits early or leaves questions unanswered:
    - Unanswered and skipped questions are included in results with is_correct=False.
    - Timed out questions have is_correct=False and selected_option_id=None.
    - Total questions reflects the full challenged set (e.g. 1 correct + 1 timeout + 2 unanswered = 4 questions, 25%).
    """
    mock_db = AsyncMock()
    project_id = uuid.uuid4()
    user_id = uuid.uuid4()
    quiz_id = uuid.uuid4()

    q1_id = uuid.uuid4()
    q2_id = uuid.uuid4()
    q3_id = uuid.uuid4()
    q4_id = uuid.uuid4()

    def make_question(qid, text, correct):
        q = QuizQuestion()
        q.id = qid
        q.quiz_id = quiz_id
        q.question_text = text
        q.options = [{"id": "A", "text": "Option A"}, {"id": "B", "text": "Option B"}]
        q.correct_option_id = correct
        q.explanation = "Test explanation"
        q.topic = "Test Topic"
        q.estimated_seconds = 60
        return q

    q1 = make_question(q1_id, "Question 1", "A")
    q2 = make_question(q2_id, "Question 2", "B")
    q3 = make_question(q3_id, "Question 3", "A")
    q4 = make_question(q4_id, "Question 4", "B")

    # Mock DB query return
    mock_exec_res = MagicMock()
    mock_exec_res.scalars.return_value.all.return_value = [q1, q2, q3, q4]
    mock_db.execute.return_value = mock_exec_res

    with patch("app.agents.quiz_agent.services.quiz_access_service.QuizAccessService.verify_project_access", new_callable=AsyncMock), \
         patch("app.shared.services.mastery_engine_service.mastery_engine_service.get_or_create_concept", new_callable=AsyncMock) as m_concept, \
         patch("app.shared.services.mastery_engine_service.mastery_engine_service.record_attempt", new_callable=AsyncMock):

        mock_concept = MagicMock()
        mock_concept.id = uuid.uuid4()
        m_concept.return_value = mock_concept

        # Student answered q1 correctly, timed out on q2, skipped q3, left q4 on early quit
        submission = HardcoreQuizSubmitRequest(
            answers={
                str(q1_id): "A",      # Correct
                str(q3_id): None,     # Explicit skip / unanswered
            },
            timed_out_question_ids=[str(q2_id)],      # Timed out
            unanswered_question_ids=[str(q4_id)],    # Early quit abandoned
            seconds_elapsed=45,
        )

        res = await HardcoreQuizService.grade_hardcore_quiz(
            db=mock_db,
            project_id=project_id,
            user_id=user_id,
            submission=submission,
        )

        # 4 total questions, 1 correct -> 25.0%
        assert res.total_questions == 4
        assert res.score == 1
        assert res.timed_out_count == 1
        assert res.percentage == 25.0
        assert len(res.results) == 4

        # Verify all questions appear in results
        results_by_id = {str(r.question_id): r for r in res.results}
        assert str(q1_id) in results_by_id
        assert results_by_id[str(q1_id)].is_correct is True

        assert str(q2_id) in results_by_id
        assert results_by_id[str(q2_id)].is_correct is False
        assert results_by_id[str(q2_id)].selected_option_id is None

        assert str(q3_id) in results_by_id
        assert results_by_id[str(q3_id)].is_correct is False
        assert results_by_id[str(q3_id)].selected_option_id is None

        assert str(q4_id) in results_by_id
        assert results_by_id[str(q4_id)].is_correct is False
        assert results_by_id[str(q4_id)].selected_option_id is None
