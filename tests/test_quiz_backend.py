import uuid
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.future import select

from app.core.config import get_settings
from app.models.user import User
from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.quiz import ProjectQuiz, QuizQuestion
from app.schemas.quiz_schema import (
    CreateQuizRequest,
    QuizResponse,
    QuizSummaryResponse,
    QuizTakeResponse,
    SaveQuizProgressRequest,
    QuizSubmitRequest,
    QuestionGradingResult,
    QuizSubmissionResultResponse,
)
from app.common.enums import QuizDifficulty, QuizStatus
from app.agents.quiz_agent.services.quiz_generator_service import (
    QuizGeneratorService,
    LLMQuizBatch,
    LLMQuizQuestion,
    LLMQuizOption,
)
from app.agents.quiz_agent.services.quiz_service import QuizService


@pytest.mark.asyncio
async def test_session_deletion_does_not_delete_quiz():
    """
    Verifies that deleting a session does NOT cascade delete the quiz referencing it.
    The quiz's context_session_id should be preserved / set to NULL safely.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"test_student_{user_id.hex[:8]}@example.com",
            full_name="Test Student",
        )
        db.add(user)
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(
            id=project_id,
            user_id=user_id,
            name="Physics 101",
            subject="Physics",
        )
        db.add(project)
        await db.commit()

        session_id = uuid.uuid4()
        session = SessionModel(
            id=session_id,
            project_id=project_id,
            user_id=user_id,
            name="Optics Lesson",
            learning_goal="Master refraction and lenses",
        )
        db.add(session)
        await db.commit()

        quiz_id = uuid.uuid4()
        quiz = ProjectQuiz(
            id=quiz_id,
            project_id=project_id,
            user_id=user_id,
            title="Optics Practice Quiz",
            prompt="Refraction principles",
            difficulty=QuizDifficulty.MEDIUM,
            max_questions=15,
            status=QuizStatus.READY,
            context_session_id=session_id,
        )
        db.add(quiz)
        await db.commit()

        for i in range(1, 16):
            q = QuizQuestion(
                id=uuid.uuid4(),
                quiz_id=quiz_id,
                question_order=i,
                question_text=f"Sample Question {i}?",
                options=[
                    {"id": "A", "text": "Option A"},
                    {"id": "B", "text": "Option B"},
                    {"id": "C", "text": "Option C"},
                    {"id": "D", "text": "Option D"},
                ],
                correct_option_id="A",
                explanation=f"Option A is correct for question {i}.",
                difficulty="medium",
                topic="Optics",
            )
            db.add(q)
        await db.commit()

        # Verify quiz exists
        q_res = await db.execute(select(ProjectQuiz).filter(ProjectQuiz.id == quiz.id))
        persisted_quiz = q_res.scalars().first()
        assert persisted_quiz is not None
        assert persisted_quiz.context_session_id == session.id

        # Delete session
        await db.delete(session)
        await db.commit()

        # Verify quiz still exists
        reloaded_q = await db.execute(select(ProjectQuiz).filter(ProjectQuiz.id == quiz.id))
        quiz_after_session_delete = reloaded_q.scalars().first()
        assert quiz_after_session_delete is not None
        assert quiz_after_session_delete.title == "Optics Practice Quiz"

        # Verify questions still intact
        questions_res = await db.execute(
            select(QuizQuestion).filter(QuizQuestion.quiz_id == quiz.id)
        )
        questions = questions_res.scalars().all()
        assert len(questions) == 15

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_quiz_generator_service_mocked():
    """
    Tests QuizGeneratorService generation flow with mock LLM output.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"quiz_user_{user_id.hex[:8]}@example.com",
            full_name="Quiz User",
        )
        db.add(user)
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(
            id=project_id,
            user_id=user_id,
            name="Calculus Prep",
            subject="Calculus",
        )
        db.add(project)
        await db.commit()

        mock_questions = [
            LLMQuizQuestion(
                question=f"What is derivative concept #{i}?",
                options=[
                    LLMQuizOption(id="A", text="Rate of change"),
                    LLMQuizOption(id="B", text="Total accumulation"),
                    LLMQuizOption(id="C", text="Constant slope"),
                    LLMQuizOption(id="D", text="Zero vector"),
                ],
                correct_option_id="A",
                explanation="Derivative represents instantaneous rate of change.",
                difficulty="medium",
                topic="Derivatives",
            )
            for i in range(1, 11)
        ]

        mock_llm_response = MagicMock()
        mock_llm_response.text = LLMQuizBatch(questions=mock_questions).model_dump_json()

        with patch(
            "app.shared.services.llm_resilience_service.llm_resilience_service.generate_content_safe",
            new=AsyncMock(return_value=mock_llm_response),
        ):
            payload = CreateQuizRequest(
                name="Derivatives Mastery",
                prompt="Derivatives and rate of change",
                max_questions=10,
                difficulty=QuizDifficulty.MEDIUM,
            )

            quiz = await QuizGeneratorService.generate_quiz(
                db=db,
                project_id=project_id,
                user_id=user_id,
                payload=payload,
            )

            assert quiz is not None
            assert quiz.title == "Derivatives Mastery"
            assert quiz.status == QuizStatus.READY
            assert len(quiz.questions) == 10
            assert quiz.questions[0].correct_option_id == "A"
            assert quiz.questions[0].options[0]["text"] == "Rate of change"

            summary_resp = QuizSummaryResponse.model_validate(quiz)
            assert summary_resp.total_questions == 10

            quiz_resp = QuizResponse.model_validate(quiz)
            assert len(quiz_resp.questions) == 10

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_quiz_service_crud_and_validation():
    """
    Tests QuizService methods:
    1. get_quiz_options
    2. create_quiz (including session context verification & rejection of invalid session_id)
    3. list_project_quizzes
    4. get_quiz_for_taking (verifying anti-cheat schema and status check)
    5. submit_quiz_answers (grading calculations)
    6. get_quiz_details
    7. delete_quiz
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        other_user_id = uuid.uuid4()

        user = User(id=user_id, email=f"svc_user_{user_id.hex[:8]}@example.com", full_name="Service Test User")
        other_user = User(id=other_user_id, email=f"other_{other_user_id.hex[:8]}@example.com", full_name="Other User")
        db.add_all([user, other_user])
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(id=project_id, user_id=user_id, name="Biology 101", subject="Biology")
        db.add(project)
        await db.commit()

        # 1. Test get_quiz_options
        options = await QuizService.get_quiz_options(db=db, project_id=project_id, user_id=user_id)
        assert "easy" in options.difficulties
        assert "ready" in options.statuses
        assert options.min_questions == 10
        assert options.max_questions == 200

        # 2. Test create_quiz with invalid session_id
        fake_session_id = uuid.uuid4()
        invalid_payload = CreateQuizRequest(
            name="Genetics Quiz",
            prompt="Mendelian inheritance",
            max_questions=10,
            difficulty=QuizDifficulty.MEDIUM,
            session_id=fake_session_id,
        )
        bg = BackgroundTasks()
        with pytest.raises(HTTPException) as exc_info:
            await QuizService.create_quiz(
                db=db,
                project_id=project_id,
                user_id=user_id,
                payload=invalid_payload,
                background_tasks=bg,
            )
        assert exc_info.value.status_code == 400

        # 3. Test create_quiz with valid parameters
        valid_payload = CreateQuizRequest(
            name="Genetics Quiz",
            prompt="Mendelian inheritance",
            max_questions=10,
            difficulty=QuizDifficulty.MEDIUM,
        )
        summary = await QuizService.create_quiz(
            db=db,
            project_id=project_id,
            user_id=user_id,
            payload=valid_payload,
            background_tasks=bg,
        )
        assert summary.title == "Genetics Quiz"
        assert summary.status == QuizStatus.GENERATING
        assert summary.total_questions == 0
        quiz_id = summary.id

        # Populate questions and set READY status
        q1_id = uuid.uuid4()
        q2_id = uuid.uuid4()
        q1 = QuizQuestion(
            id=q1_id,
            quiz_id=quiz_id,
            question_order=1,
            question_text="What is a genotype?",
            options=[
                {"id": "A", "text": "Genetic makeup"},
                {"id": "B", "text": "Physical appearance"},
                {"id": "C", "text": "Environmental factor"},
                {"id": "D", "text": "Cell division"},
            ],
            correct_option_id="A",
            explanation="Genotype refers to the genetic constitution of an organism.",
            difficulty="medium",
            topic="Genetics",
        )
        q2 = QuizQuestion(
            id=q2_id,
            quiz_id=quiz_id,
            question_order=2,
            question_text="What is a phenotype?",
            options=[
                {"id": "A", "text": "Genetic makeup"},
                {"id": "B", "text": "Observable physical trait"},
                {"id": "C", "text": "RNA sequence"},
                {"id": "D", "text": "Ribosome structure"},
            ],
            correct_option_id="B",
            explanation="Phenotype refers to the observable characteristics.",
            difficulty="medium",
            topic="Genetics",
        )
        db.add_all([q1, q2])

        q_stmt = select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id)
        q_res = await db.execute(q_stmt)
        q_obj = q_res.scalars().first()
        q_obj.status = QuizStatus.READY
        await db.commit()

        # 4. Test list_project_quizzes
        quizzes_list = await QuizService.list_project_quizzes(db=db, project_id=project_id, user_id=user_id)
        assert len(quizzes_list) >= 1
        found = next((q for q in quizzes_list if q.id == quiz_id), None)
        assert found is not None
        assert found.total_questions == 2
        assert found.status == QuizStatus.READY

        # 5. Test get_quiz_for_taking (Anti-cheat test)
        take_data = await QuizService.get_quiz_for_taking(db=db, project_id=project_id, quiz_id=quiz_id, user_id=user_id)
        assert take_data.title == "Genetics Quiz"
        assert len(take_data.questions) == 2
        take_dict = take_data.model_dump()
        for q in take_dict["questions"]:
            assert "correct_option_id" not in q
            assert "explanation" not in q
            assert "options" in q
            assert len(q["options"]) == 4

        # 5b. Test save_quiz_progress (persisting in-progress answers and elapsed time)
        progress_payload = SaveQuizProgressRequest(
            answers={str(q1_id): "A"},
            seconds_elapsed=42,
        )
        saved = await QuizService.save_quiz_progress(
            db=db,
            project_id=project_id,
            quiz_id=quiz_id,
            user_id=user_id,
            payload=progress_payload,
        )
        assert saved["success"] is True
        assert saved["saved_answers"] == {str(q1_id): "A"}
        assert saved["seconds_elapsed"] == 42

        # Verify resumption loads the saved answers and seconds_elapsed
        resumed = await QuizService.get_quiz_for_taking(db=db, project_id=project_id, quiz_id=quiz_id, user_id=user_id)
        assert resumed.saved_answers == {str(q1_id): "A"}
        assert resumed.seconds_elapsed == 42

        # 6. Test submit_quiz_answers (Grading test)
        submission = QuizSubmitRequest(
            answers={
                str(q1_id): "a",  # lowercase 'a' tests case-insensitivity
                str(q2_id): "B",  # correct 'B'
            }
        )
        result = await QuizService.submit_quiz_answers(
            db=db,
            project_id=project_id,
            quiz_id=quiz_id,
            user_id=user_id,
            submission=submission,
        )
        assert result.score == 2
        assert result.total_questions == 2
        assert result.percentage == 100.0
        assert result.results[0].is_correct is True
        assert result.results[1].is_correct is True
        assert result.results[0].explanation != ""

        # Test partial/incorrect grading
        partial_submission = QuizSubmitRequest(
            answers={
                str(q1_id): "C",  # incorrect
                str(q2_id): "B",  # correct
            }
        )
        partial_result = await QuizService.submit_quiz_answers(
            db=db,
            project_id=project_id,
            quiz_id=quiz_id,
            user_id=user_id,
            submission=partial_submission,
        )
        assert partial_result.score == 1
        assert partial_result.total_questions == 2
        assert partial_result.percentage == 50.0
        assert partial_result.results[0].is_correct is False
        assert partial_result.results[1].is_correct is True

        # 7. Test get_quiz_details (teacher view includes answers and explanations)
        details = await QuizService.get_quiz_details(db=db, project_id=project_id, quiz_id=quiz_id, user_id=user_id)
        assert details.id == quiz_id
        assert len(details.questions) == 2
        assert details.questions[0].correct_option_id == "A"
        assert details.questions[0].explanation != ""

        # 8. Test unauthorized access check
        with pytest.raises(HTTPException) as exc_auth:
            await QuizService.get_quiz_details(db=db, project_id=project_id, quiz_id=quiz_id, user_id=other_user_id)
        assert exc_auth.value.status_code == 404

        # 9. Test delete_quiz
        delete_res = await QuizService.delete_quiz(db=db, project_id=project_id, quiz_id=quiz_id, user_id=user_id)
        assert delete_res["success"] is True

        # Verify quiz is deleted
        with pytest.raises(HTTPException):
            await QuizService.get_quiz_details(db=db, project_id=project_id, quiz_id=quiz_id, user_id=user_id)

        # Cleanup
        await db.delete(user)
        await db.delete(other_user)
        await db.commit()

    await engine.dispose()
