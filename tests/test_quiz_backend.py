import uuid
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from fastapi import BackgroundTasks, HTTPException
from sqlalchemy.ext.asyncio import create_async_engine, AsyncSession, async_sessionmaker
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload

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
from app.schemas.hardcore_quiz_schema import (
    HardcoreQuizLaunchRequest,
    HardcoreQuizSubmitRequest,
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
async def test_quiz_generator_service_async_mocked():
    """
    Tests QuizGeneratorService.generate_quiz_async background worker flow.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"quiz_async_{user_id.hex[:8]}@example.com",
            full_name="Async Quiz User",
        )
        db.add(user)
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(
            id=project_id,
            user_id=user_id,
            name="Linear Algebra",
            subject="Mathematics",
        )
        db.add(project)
        await db.commit()

        quiz_id = uuid.uuid4()
        quiz = ProjectQuiz(
            id=quiz_id,
            project_id=project_id,
            user_id=user_id,
            title="Eigenvalues Quiz",
            prompt="Eigenvalues and eigenvectors",
            difficulty=QuizDifficulty.HARD,
            max_questions=10,
            status=QuizStatus.GENERATING,
        )
        db.add(quiz)
        await db.commit()

        mock_questions = [
            LLMQuizQuestion(
                question=f"What is eigenvalue concept #{i}?",
                options=[
                    LLMQuizOption(id="A", text="Scalar factor $\\lambda$"),
                    LLMQuizOption(id="B", text="Determinant zero"),
                    LLMQuizOption(id="C", text="Identity matrix"),
                    LLMQuizOption(id="D", text="Null vector"),
                ],
                correct_option_id="A",
                explanation="Eigenvalues satisfy $Av = \\lambda v$.",
                difficulty="hard",
                topic="Eigenvalues",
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
                name="Eigenvalues Quiz",
                prompt="Eigenvalues and eigenvectors",
                max_questions=10,
                difficulty=QuizDifficulty.HARD,
            )

            await QuizGeneratorService.generate_quiz_async(
                quiz_id=quiz_id,
                project_id=project_id,
                user_id=user_id,
                payload=payload,
                session_factory=session_factory,
            )

            # Verify in DB (expire test session cache first to read from DB)
            db.expire_all()
            stmt = select(ProjectQuiz).options(selectinload(ProjectQuiz.questions)).filter(ProjectQuiz.id == quiz_id)
            res = await db.execute(stmt)
            updated_quiz = res.scalars().first()

            assert updated_quiz is not None
            assert updated_quiz.status == QuizStatus.READY
            assert len(updated_quiz.questions) == 10
            assert updated_quiz.questions[0].correct_option_id == "A"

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

        q_obj = await db.get(ProjectQuiz, quiz_id)
        assert q_obj is not None, f"ProjectQuiz with id {quiz_id} not found in database session"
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


@pytest.mark.asyncio
async def test_project_deletion_does_not_delete_quiz_and_reappears_in_new_project():
    """
    Verifies that:
    1. Deleting a project does NOT delete the quizzes; project_id is set to NULL.
    2. Even when all projects are deleted, the user's quizzes remain in the DB.
    3. When a new project is created, listing quizzes retrieves all user's previous MCQs.
    4. Taking, saving progress, and grading works on quizzes whose project was deleted.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"decoupled_quiz_{user_id.hex[:8]}@example.com",
            full_name="Decoupled Quiz User",
        )
        db.add(user)
        await db.commit()

        # Create Project 1
        project_1_id = uuid.uuid4()
        project_1 = Project(
            id=project_1_id,
            user_id=user_id,
            name="Biology Alpha",
            subject="Biology",
        )
        db.add(project_1)
        await db.commit()

        # Create Quiz 1 in Project 1
        quiz_id = uuid.uuid4()
        quiz = ProjectQuiz(
            id=quiz_id,
            project_id=project_1_id,
            user_id=user_id,
            title="Cellular Respiration MCQ",
            prompt="Glycolysis and Krebs cycle",
            difficulty=QuizDifficulty.HARD,
            max_questions=10,
            status=QuizStatus.READY,
        )
        db.add(quiz)
        await db.commit()

        q1 = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=quiz_id,
            question_order=1,
            question_text="Where does glycolysis occur?",
            options=[
                {"id": "A", "text": "Cytoplasm"},
                {"id": "B", "text": "Mitochondrial matrix"},
                {"id": "C", "text": "Cristae"},
                {"id": "D", "text": "Nucleus"},
            ],
            correct_option_id="A",
            explanation="Glycolysis takes place in the cytoplasm.",
            difficulty="hard",
            topic="Glycolysis",
        )
        db.add(q1)
        await db.commit()

        # 1. Delete Project 1
        await db.delete(project_1)
        await db.commit()
        db.expire_all()

        # 2. Verify quiz still exists in DB and project_id is None
        reloaded_res = await db.execute(select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id))
        reloaded_quiz = reloaded_res.scalars().first()
        assert reloaded_quiz is not None
        assert reloaded_quiz.project_id is None
        assert reloaded_quiz.title == "Cellular Respiration MCQ"

        # 3. Create Project 2
        project_2_id = uuid.uuid4()
        project_2 = Project(
            id=project_2_id,
            user_id=user_id,
            name="Biology Beta",
            subject="Advanced Biology",
        )
        db.add(project_2)
        await db.commit()

        # 4. List quizzes in Project 2 context -> should return Quiz 1!
        quizzes = await QuizService.list_project_quizzes(db, project_2_id, user_id)
        assert len(quizzes) == 1
        assert quizzes[0].id == quiz_id
        assert quizzes[0].title == "Cellular Respiration MCQ"

        # 5. Take quiz in Project 2 context
        take_data = await QuizService.get_quiz_for_taking(db, project_2_id, quiz_id, user_id)
        assert take_data.id == quiz_id
        assert len(take_data.questions) == 1

        # 6. Save progress and submit answers
        save_res = await QuizService.save_quiz_progress(
            db, project_2_id, quiz_id, user_id,
            SaveQuizProgressRequest(answers={str(q1.id): "A"}, seconds_elapsed=25)
        )
        assert save_res["success"] is True

        submit_res = await QuizService.submit_quiz_answers(
            db, project_2_id, quiz_id, user_id,
            QuizSubmitRequest(answers={str(q1.id): "A"}, seconds_elapsed=30)
        )
        assert submit_res.score == 1
        assert submit_res.percentage == 100.0

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_session_from_different_project_as_data_source():
    """
    Verifies that a user can select a session from Project A as grounding context
    when creating a quiz in Project B.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"multi_proj_{user_id.hex[:8]}@example.com",
            full_name="Multi Project User",
        )
        db.add(user)
        await db.commit()

        # Project 1 with a session
        proj_1_id = uuid.uuid4()
        proj_1 = Project(id=proj_1_id, user_id=user_id, name="Project Alpha")
        db.add(proj_1)
        await db.commit()

        sess_1_id = uuid.uuid4()
        sess_1 = SessionModel(
            id=sess_1_id,
            project_id=proj_1_id,
            user_id=user_id,
            name="Alpha Session",
            learning_goal="Master basic algebra",
        )
        db.add(sess_1)
        await db.commit()

        # Project 2
        proj_2_id = uuid.uuid4()
        proj_2 = Project(id=proj_2_id, user_id=user_id, name="Project Beta")
        db.add(proj_2)
        await db.commit()

        # Create quiz in Project 2 referencing session from Project 1
        bg = BackgroundTasks()
        created_quiz = await QuizService.create_quiz(
            db=db,
            project_id=proj_2_id,
            user_id=user_id,
            payload=CreateQuizRequest(
                name="Cross-Project Algebra Quiz",
                prompt="Algebra concepts",
                max_questions=10,
                difficulty=QuizDifficulty.EASY,
                session_id=sess_1_id,
            ),
            background_tasks=bg,
        )

        assert created_quiz is not None
        assert created_quiz.title == "Cross-Project Algebra Quiz"
        assert created_quiz.context_session_id == sess_1_id

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_quiz_has_completed_once_persists_on_retake():
    """
    Verifies that when a student completes a quiz:
    1. is_completed = True, has_completed_once = True
    2. When the student resets/re-takes the quiz with reset_completion=True:
       is_completed = False, BUT has_completed_once REMAINS True!
    3. Details endpoint returns has_completed_once = True so answer keys remain unlocked.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"retake_user_{user_id.hex[:8]}@example.com",
            full_name="Retake Student",
        )
        db.add(user)
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(
            id=project_id,
            user_id=user_id,
            name="Chemistry 101",
        )
        db.add(project)
        await db.commit()

        quiz_id = uuid.uuid4()
        quiz = ProjectQuiz(
            id=quiz_id,
            project_id=project_id,
            user_id=user_id,
            title="Periodic Table Quiz",
            prompt="Elements and atomic numbers",
            difficulty=QuizDifficulty.EASY,
            max_questions=10,
            status=QuizStatus.READY,
        )
        db.add(quiz)
        await db.commit()

        q1 = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=quiz_id,
            question_order=1,
            question_text="What is the symbol for Hydrogen?",
            options=[{"id": "A", "text": "H"}, {"id": "B", "text": "He"}],
            correct_option_id="A",
            explanation="Hydrogen has the chemical symbol H.",
        )
        db.add(q1)
        await db.commit()

        # 1. Initial State: not completed
        initial_details = await QuizService.get_quiz_details(db, project_id, quiz_id, user_id)
        assert initial_details.is_completed is False
        assert initial_details.has_completed_once is False

        # 2. Submit answers
        sub_res = await QuizService.submit_quiz_answers(
            db, project_id, quiz_id, user_id,
            QuizSubmitRequest(answers={str(q1.id): "A"}, seconds_elapsed=45)
        )
        assert sub_res.score == 1

        db.expire_all()
        after_sub = await QuizService.get_quiz_details(db, project_id, quiz_id, user_id)
        assert after_sub.is_completed is True
        assert after_sub.has_completed_once is True

        # 3. Retake / reset progress
        await QuizService.save_quiz_progress(
            db, project_id, quiz_id, user_id,
            SaveQuizProgressRequest(answers={}, seconds_elapsed=0, reset_completion=True)
        )

        db.expire_all()
        after_reset = await QuizService.get_quiz_details(db, project_id, quiz_id, user_id)
        assert after_reset.is_completed is False
        assert after_reset.has_completed_once is True  # Persisted!

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_hardcore_quiz_mode_flow():
    """
    Verifies Hardcore mode:
    1. Rejects pool creation when user has fewer than 3 ready quizzes.
    2. Allows pool generation when >= 3 ready quizzes exist, shuffling up to 50 questions with estimated_seconds.
    3. Accurately grades submissions with answers and timeouts.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"test_hardcore_{user_id.hex[:6]}@example.com",
            full_name="Hardcore Tester",
        )
        db.add(user)
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(
            id=project_id,
            user_id=user_id,
            name="Science Hub",
            subject="Physics",
        )
        db.add(project)
        await db.commit()

        # Step 1: Only 2 quizzes exist -> pool generation must fail with 400
        created_quiz_ids = []
        for i in range(2):
            q_id = uuid.uuid4()
            created_quiz_ids.append(q_id)
            quiz = ProjectQuiz(
                id=q_id,
                project_id=project_id,
                user_id=user_id,
                title=f"Quiz {i + 1}",
                prompt=f"Topic {i + 1}",
                difficulty=QuizDifficulty.MEDIUM,
                max_questions=10,
                status=QuizStatus.READY,
            )
            db.add(quiz)
            q_model = QuizQuestion(
                id=uuid.uuid4(),
                quiz_id=q_id,
                question_order=1,
                question_text=f"Question {i + 1}?",
                options=[{"id": "A", "text": "Opt A"}, {"id": "B", "text": "Opt B"}],
                correct_option_id="A",
                explanation="Explanation",
                estimated_seconds=45,
            )
            db.add(q_model)
        await db.commit()

        # Attempt to get hardcore pool with only 2 quizzes -> should raise HTTPException 400
        with pytest.raises(HTTPException) as exc_info:
            await QuizService.get_hardcore_quiz_pool(
                db=db,
                project_id=project_id,
                user_id=user_id,
                payload=HardcoreQuizLaunchRequest(max_questions=50)
            )
        assert exc_info.value.status_code == 400
        assert "3 ready MCQ quizzes" in exc_info.value.detail

        # Step 2: Add a 3rd quiz -> now pool generation succeeds!
        q3_id = uuid.uuid4()
        quiz3 = ProjectQuiz(
            id=q3_id,
            project_id=project_id,
            user_id=user_id,
            title="Quiz 3",
            prompt="Topic 3",
            difficulty=QuizDifficulty.HARD,
            max_questions=10,
            status=QuizStatus.READY,
        )
        db.add(quiz3)
        q3_question = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=q3_id,
            question_order=1,
            question_text="Question 3?",
            options=[{"id": "A", "text": "Yes"}, {"id": "B", "text": "No"}],
            correct_option_id="B",
            explanation="Explanation for 3",
            estimated_seconds=75,
        )
        db.add(q3_question)
        await db.commit()

        pool_res = await QuizService.get_hardcore_quiz_pool(
            db=db,
            project_id=project_id,
            user_id=user_id,
            payload=HardcoreQuizLaunchRequest(max_questions=50)
        )
        assert pool_res.is_unlocked is True
        assert pool_res.total_available_questions == 3
        assert len(pool_res.questions) == 3
        assert all(q.estimated_seconds in [45, 75] for q in pool_res.questions)

        # Test filtering by specific quiz_ids (e.g. only quiz 1 & 2)
        filtered_pool_res = await QuizService.get_hardcore_quiz_pool(
            db=db,
            project_id=project_id,
            user_id=user_id,
            payload=HardcoreQuizLaunchRequest(quiz_ids=[created_quiz_ids[0], created_quiz_ids[1]], max_questions=50)
        )
        assert filtered_pool_res.total_available_questions == 2
        assert len(filtered_pool_res.questions) == 2
        assert len(filtered_pool_res.covered_quiz_ids) == 2

        # Step 3: Test grading with 1 correct answer and 1 timeout using distinct questions from the pool
        q_first = pool_res.questions[0]
        q_second = pool_res.questions[1]

        # Let's find correct answer for q_first from DB
        q_first_db = (await db.execute(select(QuizQuestion).filter(QuizQuestion.id == q_first.id))).scalars().first()
        correct_ans = str(q_first_db.correct_option_id) if q_first_db else "A"

        grade_res = await QuizService.grade_hardcore_quiz(
            db=db,
            project_id=project_id,
            user_id=user_id,
            submission=HardcoreQuizSubmitRequest(
                answers={str(q_first.id): correct_ans},
                timed_out_question_ids=[str(q_second.id)],
                seconds_elapsed=30,
            )
        )
        assert grade_res.total_questions == 2
        assert grade_res.score == 1
        assert grade_res.timed_out_count == 1
        assert grade_res.percentage == 50.0

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()


@pytest.mark.asyncio
async def test_quiz_retry_flow():
    """
    Tests the QuizService.retry_quiz workflow:
    1. Creates a quiz in FAILED state.
    2. Calls retry_quiz.
    3. Confirms quiz status is reset to GENERATING, error_message is cleared,
       and background generation task is scheduled.
    """
    async_db_url = get_settings().DATABASE_URL.replace("postgresql://", "postgresql+asyncpg://")
    engine = create_async_engine(async_db_url, echo=False)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)

    async with session_factory() as db:
        user_id = uuid.uuid4()
        user = User(
            id=user_id,
            email=f"retry_test_{user_id.hex[:8]}@example.com",
            full_name="Retry Test User",
        )
        db.add(user)
        await db.commit()

        project_id = uuid.uuid4()
        project = Project(
            id=project_id,
            user_id=user_id,
            name="Retry Test Project",
            subject="Science",
        )
        db.add(project)
        await db.commit()

        quiz_id = uuid.uuid4()
        quiz = ProjectQuiz(
            id=quiz_id,
            project_id=project_id,
            user_id=user_id,
            title="Failed Quiz To Retry",
            prompt="Organic chemistry basics",
            difficulty=QuizDifficulty.MEDIUM,
            max_questions=10,
            status=QuizStatus.FAILED,
            error_message="Simulated upstream network timeout during AI batch generation",
        )
        db.add(quiz)
        await db.commit()

        bg_tasks = BackgroundTasks()
        retry_res = await QuizService.retry_quiz(
            db=db,
            project_id=project_id,
            quiz_id=quiz_id,
            user_id=user_id,
            background_tasks=bg_tasks,
        )

        assert retry_res.id == quiz_id
        assert retry_res.status == QuizStatus.GENERATING
        assert retry_res.error_message is None
        assert len(bg_tasks.tasks) == 1

        # Check DB state
        refreshed_quiz = (await db.execute(select(ProjectQuiz).filter(ProjectQuiz.id == quiz_id))).scalars().first()
        assert refreshed_quiz is not None
        assert refreshed_quiz.status == QuizStatus.GENERATING
        assert refreshed_quiz.error_message is None

        # Cleanup
        await db.delete(user)
        await db.commit()

    await engine.dispose()




