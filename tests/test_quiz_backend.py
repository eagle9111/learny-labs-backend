import asyncio
import uuid
import re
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

        mock_concepts = [
            ("What is a derivative in calculus?", "Rate of change"),
            ("What does the second derivative test determine?", "Concavity and inflection points"),
            ("Which rule differentiates a product of two functions?", "Product rule"),
            ("Which rule is used for differentiating composite functions?", "Chain rule"),
            ("What is the derivative of the natural logarithm ln(x)?", "1 over x"),
            ("What does Rolle's Theorem guarantee?", "At least one point where derivative is zero"),
            ("What does the Mean Value Theorem state?", "Instantaneous rate equals average rate"),
            ("What is the derivative of sin(x)?", "cos(x)"),
            ("What is an antiderivative?", "A function whose derivative is the given function"),
            ("What is L'Hopital's Rule applied to?", "Indeterminate limits of forms 0/0 or inf/inf"),
        ]
        mock_questions = [
            LLMQuizQuestion(
                question=q,
                options=[
                    LLMQuizOption(id="A", text=ans),
                    LLMQuizOption(id="B", text=f"Incorrect alternative B for concept {idx}"),
                    LLMQuizOption(id="C", text=f"Incorrect alternative C for concept {idx}"),
                    LLMQuizOption(id="D", text=f"Incorrect alternative D for concept {idx}"),
                ],
                correct_option_id="A",
                explanation=f"Explanation for concept {idx}: {ans}.",
                difficulty="medium",
                topic="Derivatives",
            )
            for idx, (q, ans) in enumerate(mock_concepts, start=1)
        ]

        mock_llm_json = LLMQuizBatch(questions=mock_questions).model_dump()

        with patch(
            "app.core.llm.llm_service.generate_json_from_prompt",
            new=AsyncMock(return_value=mock_llm_json),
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

        mock_concepts = [
            ("What is the definition of an eigenvalue lambda?", "Scalar factor $\\lambda$"),
            ("What is the characteristic equation used to find eigenvalues?", "det(A - lambda I) = 0"),
            ("What is the trace of a square matrix equal to?", "Sum of its eigenvalues"),
            ("What is the determinant of a matrix equal to in terms of eigenvalues?", "Product of its eigenvalues"),
            ("What property do eigenvectors corresponding to distinct eigenvalues have?", "They are linearly independent"),
            ("What does it mean if a matrix is diagonalizable?", "It has an invertible matrix of eigenvectors"),
            ("What are the eigenvalues of a symmetric real matrix?", "Always real numbers"),
            ("What is the spectral radius of a matrix?", "Maximum absolute value of its eigenvalues"),
            ("What does the Cayley-Hamilton theorem state?", "Every square matrix satisfies its own characteristic polynomial"),
            ("What is an orthogonal matrix?", "A matrix whose transpose is equal to its inverse"),
        ]
        mock_questions = [
            LLMQuizQuestion(
                question=q,
                options=[
                    LLMQuizOption(id="A", text=ans),
                    LLMQuizOption(id="B", text=f"Alternative vector option B for {idx}"),
                    LLMQuizOption(id="C", text=f"Alternative vector option C for {idx}"),
                    LLMQuizOption(id="D", text=f"Alternative vector option D for {idx}"),
                ],
                correct_option_id="A",
                explanation=f"Linear algebra explanation for {idx}: {ans}.",
                difficulty="hard",
                topic="Eigenvalues",
            )
            for idx, (q, ans) in enumerate(mock_concepts, start=1)
        ]

        mock_llm_json = LLMQuizBatch(questions=mock_questions).model_dump()

        with patch(
            "app.core.llm.llm_service.generate_json_from_prompt",
            new=AsyncMock(return_value=mock_llm_json),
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

        user = User(id=user_id, email=f"svc_user_{user_id.hex[:8]}@example.com", full_name="Service Test User", credits=100)
        other_user = User(id=other_user_id, email=f"other_{other_user_id.hex[:8]}@example.com", full_name="Other User", credits=100)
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

        # 8b. Test delete_quiz fails if quiz is GENERATING
        q_generating = ProjectQuiz(
            project_id=project_id,
            user_id=user_id,
            title="Generating Quiz",
            prompt="Generating test",
            status=QuizStatus.GENERATING,
        )
        db.add(q_generating)
        await db.commit()
        await db.refresh(q_generating)

        with pytest.raises(HTTPException) as exc_gen:
            await QuizService.delete_quiz(db=db, project_id=project_id, quiz_id=q_generating.id, user_id=user_id)
        assert exc_gen.value.status_code == 400
        assert "Cannot delete a quiz while it is being generated" in exc_gen.value.detail

        # Cleanup generating quiz
        await db.delete(q_generating)
        await db.commit()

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
            credits=100,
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

        # Step 4: Add duplicate question across quizzes -> verify pool deduplicates it
        q_dup = QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=q3_id,
            question_order=2,
            question_text="Question 1?",  # Duplicate of Question 1 from Quiz 1
            options=[{"id": "A", "text": "Opt A"}, {"id": "B", "text": "Opt B"}],
            correct_option_id="A",
            explanation="Explanation",
            estimated_seconds=45,
        )
        db.add(q_dup)
        await db.commit()

        dedup_pool = await QuizService.get_hardcore_quiz_pool(
            db=db,
            project_id=project_id,
            user_id=user_id,
            payload=HardcoreQuizLaunchRequest(max_questions=30)
        )
        # Even though 4 question records exist in DB, "Question 1?" is duplicated, so pool must have exactly 3 unique questions
        assert dedup_pool.total_available_questions == 3
        assert len(dedup_pool.questions) == 3
        pool_texts = [q.question_text.strip().lower() for q in dedup_pool.questions]
        assert len(pool_texts) == len(set(pool_texts)), "Duplicate question texts found in hardcore pool!"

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


@pytest.mark.asyncio
async def test_quiz_generator_deduplication():
    """
    Verifies that QuizGeneratorService accurately detects and filters duplicate MCQs:
    1. Exact normalized stems with varying punctuation/case
    2. Paraphrased questions with high Jaccard token overlap
    3. Questions with identical/overlapping answer options
    4. Valid distinct questions are preserved
    """
    from app.agents.quiz_agent.services.quiz_generator_service import (
        QuizGeneratorService,
        LLMQuizQuestion,
        LLMQuizOption,
    )

    # 1. Test stem normalization
    stem1 = "What is the powerhouse of the cell?"
    stem2 = "what  is the powerhouse of the cell???"
    stem3 = "What is the powerhouse of the cell? ($E = mc^2$)"
    norm1 = QuizGeneratorService._normalize_question_stem(stem1)
    norm2 = QuizGeneratorService._normalize_question_stem(stem2)
    assert norm1 == norm2 == "what is the powerhouse of the cell"

    # 2. Test exact duplicate
    q_base = LLMQuizQuestion(
        question_text="What is the powerhouse of the cell?",
        options=[
            {"id": "A", "text": "Mitochondria"},
            {"id": "B", "text": "Nucleus"},
            {"id": "C", "text": "Ribosome"},
            {"id": "D", "text": "Chloroplast"},
        ],
        correct_option_id="A",
        explanation="Mitochondria produce ATP.",
    )

    q_exact_dup = LLMQuizQuestion(
        question_text="WHAT IS THE POWERHOUSE OF THE CELL?!?!",
        options=[
            {"id": "A", "text": "Mitochondria"},
            {"id": "B", "text": "Nucleus"},
            {"id": "C", "text": "Ribosome"},
            {"id": "D", "text": "Chloroplast"},
        ],
        correct_option_id="A",
        explanation="Same concept.",
    )
    assert QuizGeneratorService._is_duplicate_question(q_exact_dup, [q_base]) is True

    # 3. Test high overlap / paraphrased duplicate
    q_paraphrase = LLMQuizQuestion(
        question_text="Which organelle is considered the powerhouse of the cell?",
        options=[
            {"id": "A", "text": "Mitochondria"},
            {"id": "B", "text": "Nucleus"},
            {"id": "C", "text": "Ribosome"},
            {"id": "D", "text": "Chloroplast"},
        ],
        correct_option_id="A",
        explanation="Mitochondria generates cellular energy.",
    )
    assert QuizGeneratorService._is_duplicate_question(q_paraphrase, [q_base]) is True

    # 4. Test distinct question is NOT flagged as duplicate
    q_distinct = LLMQuizQuestion(
        question_text="Which organelle synthesizes proteins in the cytoplasm?",
        options=[
            {"id": "A", "text": "Ribosome"},
            {"id": "B", "text": "Golgi apparatus"},
            {"id": "C", "text": "Lysosome"},
            {"id": "D", "text": "Vacuole"},
        ],
        correct_option_id="A",
        explanation="Ribosomes translate mRNA into polypeptide chains.",
    )
    assert QuizGeneratorService._is_duplicate_question(q_distinct, [q_base]) is False


@pytest.mark.asyncio
async def test_quiz_generator_concurrent_large_batch():
    """
    Verifies that _generate_all_questions partitions large question requests (e.g. 150 questions)
    into concurrent batches, correctly gathers them, and returns target questions.
    """
    call_count = 0

    async def mock_generate_batch(system_instruction: str, batch_prompt: str):
        nonlocal call_count
        call_count += 1
        # Extract requested batch count from prompt
        m = re.search(r"REQUIRED QUESTIONS IN THIS BATCH: (\d+)", batch_prompt)
        count = int(m.group(1)) if m else 30
        questions = []
        for i in range(count):
            q_id = f"batch_{call_count}_q_{i}"
            unique_concept = f"ConceptTheta_{call_count}_{i} ProtocolVariant_{call_count}_{i}"
            questions.append(
                LLMQuizQuestion(
                    question_text=f"How does {unique_concept} resolve consistency boundary condition {i} in distributed node topology {call_count}?",
                    options=[
                        LLMQuizOption(id="A", text=f"Correct invariant for {unique_concept}"),
                        LLMQuizOption(id="B", text=f"Incorrect assumption for {unique_concept}"),
                        LLMQuizOption(id="C", text=f"Secondary parameter for {unique_concept}"),
                        LLMQuizOption(id="D", text=f"Invalid boundary for {unique_concept}"),
                    ],
                    correct_option_id="A",
                    explanation=f"Detailed theoretical explanation for {unique_concept}.",
                    difficulty="medium",
                    topic="Distributed Systems",
                    estimated_seconds=60,
                )
            )
        return questions

    payload = CreateQuizRequest(
        name="Large Scale Test",
        prompt="Distributed Systems Architecture",
        max_questions=150,
        difficulty=QuizDifficulty.MEDIUM,
    )

    with patch.object(QuizGeneratorService, "_generate_batch", side_effect=mock_generate_batch):
        questions = await QuizGeneratorService._generate_all_questions(
            target_questions=150,
            payload=payload,
            language_val="English",
            diff_val="medium",
            grade_val="General",
            curriculum_val="Standard Academic",
            context_str="Test Context",
        )

        assert len(questions) == 150
        assert call_count >= 5  # Verified that it partitioned into 5 concurrent batches!


@pytest.mark.asyncio
async def test_modular_quiz_architecture():
    """
    Verifies that the modular quiz services function correctly:
    1. QuizPromptBuilder constructs targeted instructions and batch prompts
    2. QuizDeduplicator correctly normalizes and detects duplicates
    3. Global semaphore controls concurrency
    """
    from app.agents.quiz_agent.services.quiz_prompt_builder import QuizPromptBuilder
    from app.agents.quiz_agent.services.quiz_deduplicator import QuizDeduplicator
    from app.agents.quiz_agent.services.quiz_generator_service import get_global_quiz_semaphore
    from app.agents.quiz_agent.schemas import LLMQuizQuestion, LLMQuizOption

    # 1. Test QuizPromptBuilder
    sys_inst = QuizPromptBuilder.build_system_instruction(
        language_val="English",
        diff_val="hard",
        curriculum_val="AP Biology",
        grade_val="Grade 12",
    )
    assert "AP Biology" in sys_inst
    assert "HARD" in sys_inst

    batch_prompt = QuizPromptBuilder.build_batch_prompt(
        prompt="Cellular Respiration",
        language_val="English",
        diff_val="hard",
        grade_val="Grade 12",
        curriculum_val="AP Biology",
        count=30,
        batch_idx=0,
        num_batches=5,
        context_str="Sample context",
    )
    assert "THEMATIC FOCUS CLUSTER (1/5)" in batch_prompt
    assert "Cellular Respiration" in batch_prompt

    topup_prompt = QuizPromptBuilder.build_topup_prompt(
        prompt="Cellular Respiration",
        language_val="English",
        diff_val="hard",
        grade_val="Grade 12",
        curriculum_val="AP Biology",
        deficit=5,
        context_str="Sample context",
        recent_stems=["What is ATP synthase?"],
    )
    assert "REQUIRED QUESTIONS IN THIS BATCH: 5" in topup_prompt
    assert "What is ATP synthase?" in topup_prompt

    # 2. Test QuizDeduplicator
    stem = "Explain the function of  $E = mc^2$  in relativity??"
    assert QuizDeduplicator.normalize_question_stem(stem) == "explain the function of e mc2 in relativity"

    q1 = LLMQuizQuestion(
        question_text="What is the role of ribosomes in protein synthesis?",
        options=[
            {"id": "A", "text": "Synthesize proteins"},
            {"id": "B", "text": "Store DNA"},
            {"id": "C", "text": "Breakdown waste"},
            {"id": "D", "text": "Produce ATP"},
        ],
        correct_option_id="A",
    )
    q2 = LLMQuizQuestion(
        question_text="what is the role of ribosomes in protein synthesis???",
        options=[
            {"id": "A", "text": "Synthesize proteins"},
            {"id": "B", "text": "Store DNA"},
            {"id": "C", "text": "Breakdown waste"},
            {"id": "D", "text": "Produce ATP"},
        ],
        correct_option_id="A",
    )
    assert QuizDeduplicator.is_duplicate_question(q2, [q1]) is True

    # 3. Test Global Semaphore
    sem = get_global_quiz_semaphore()
    assert isinstance(sem, asyncio.Semaphore)


@pytest.mark.asyncio
async def test_fast_lane_vs_bulk_lane_isolation():
    """
    Verifies that quizzes <= 25 questions use the Fast Lane (1 single immediate batch)
    and never block on the bulk queue.
    """
    from app.agents.quiz_agent.services.quiz_generator_service import (
        QuizGeneratorService,
        get_fast_lane_semaphore,
        get_global_quiz_semaphore,
    )

    fast_sem = get_fast_lane_semaphore()
    assert isinstance(fast_sem, asyncio.Semaphore)

    call_count = 0

    async def mock_batch(*args, **kwargs):
        nonlocal call_count
        call_count += 1
        questions_data = [
            ("Which cellular organelle is responsible for producing ATP via oxidative phosphorylation?", "Mitochondria"),
            ("Identify the structure in plant cells that facilitates photosynthesis.", "Chloroplast"),
            ("What multi-protein complex translates messenger RNA into peptide chains?", "Ribosome"),
            ("Where is genomic DNA sequestered within a eukaryotic cell?", "Nucleus"),
            ("Which membrane network synthesizes phospholipids and steroid hormones?", "Endoplasmic reticulum"),
            ("How does the Golgi apparatus process newly synthesized glycoproteins?", "Vesicular sorting"),
            ("Explain how hydrolytic enzymes function within lysosomes.", "Acidic degradation"),
            ("Describe the metabolic role of peroxisomes in hydrogen peroxide catabolism.", "Fatty acid oxidation"),
            ("What provides mechanical structural stability to the cytoplasmic matrix?", "Cytoskeleton"),
            ("Discuss how plant central vacuoles maintain hydrostatic turgor pressure.", "Osmotic fluid regulation"),
        ]
        return [
            LLMQuizQuestion(
                question_text=q_text,
                options=[
                    LLMQuizOption(id="A", text=ans),
                    LLMQuizOption(id="B", text=f"Incorrect distractor 1 for {ans}"),
                    LLMQuizOption(id="C", text=f"Incorrect distractor 2 for {ans}"),
                    LLMQuizOption(id="D", text=f"Incorrect distractor 3 for {ans}"),
                ],
                correct_option_id="A",
                difficulty="medium",
                topic="Biology",
                estimated_seconds=60,
            )
            for q_text, ans in questions_data
        ]

    payload = CreateQuizRequest(
        name="Fast Quiz",
        prompt="Cell Biology",
        max_questions=10,
        difficulty=QuizDifficulty.MEDIUM,
    )

    with patch.object(QuizGeneratorService, "_generate_batch", side_effect=mock_batch):
        questions = await QuizGeneratorService._generate_all_questions(
            target_questions=10,
            payload=payload,
            language_val="English",
            diff_val="medium",
            grade_val="General",
            curriculum_val="Standard Academic",
            context_str="Test",
        )
        assert len(questions) == 10
        # Verified: Fast Lane only used exactly 1 single batch call!
        assert call_count == 1


@pytest.mark.asyncio
async def test_continue_quiz_generation():
    """
    Verifies that continue_quiz appends missing questions when current questions < max_questions.
    """
    from app.agents.quiz_agent.services.quiz_service import QuizService

    user_id = uuid.uuid4()
    project_id = uuid.uuid4()
    quiz_id = uuid.uuid4()

    mock_quiz = ProjectQuiz(
        id=quiz_id,
        user_id=user_id,
        project_id=project_id,
        title="Incomplete Quiz",
        prompt="Biology",
        difficulty=QuizDifficulty.MEDIUM,
        max_questions=150,
        status=QuizStatus.READY,
    )
    # Simulate 143 existing questions
    mock_quiz.questions = [
        QuizQuestion(
            id=uuid.uuid4(),
            quiz_id=quiz_id,
            question_order=i,
            question_text=f"Question {i}",
            options=[{"id": "A", "text": "Ans"}],
            correct_option_id="A",
            explanation="Exp",
        )
        for i in range(1, 144)
    ]

    mock_db = AsyncMock(spec=AsyncSession)
    bg = BackgroundTasks()

    with patch("app.agents.quiz_agent.services.quiz_access_service.QuizAccessService.verify_project_access", return_value=None):
        with patch("app.agents.quiz_agent.services.quiz_access_service.QuizAccessService.get_user_quiz", return_value=mock_quiz):
            resp = await QuizService.continue_quiz(
                db=mock_db,
                project_id=project_id,
                quiz_id=quiz_id,
                user_id=user_id,
                background_tasks=bg,
            )

            assert resp.id == quiz_id
            assert resp.status == QuizStatus.GENERATING
            assert len(bg.tasks) == 1
            # Check deficit calculation: 150 - 143 = 7
            task = bg.tasks[0]
            assert task.func == QuizGeneratorService.continue_quiz_generation_async
            assert task.args == (quiz_id, project_id, user_id, 7)






