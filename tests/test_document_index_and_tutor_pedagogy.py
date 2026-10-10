import uuid
import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from app.common.enums import DocumentKind, TutorOpeningMode
from app.models.project_document import ProjectDocument
from app.models.session import Session as SessionModel
from app.models.project import Project
from app.shared.services.document_index_service import document_index_service
from app.shared.services.cache_service import cache_service
from app.shared.tools.document_tool import QUERY_NOT_FOUND_MARKER, execute as execute_doc_tool
from app.agents.classroom_agent.services.prompt_builder import tutor_prompt_builder
from app.agents.classroom_agent.services.pipelines.context_pipeline_service import context_pipeline_service


@pytest.mark.asyncio
async def test_document_enums():
    assert DocumentKind.WORKSHEET.value == "worksheet"
    assert DocumentKind.TEXTBOOK.value == "textbook"
    assert DocumentKind.NOTES.value == "notes"
    assert DocumentKind.UNREADABLE.value == "unreadable"

    assert TutorOpeningMode.PICK_PROBLEM.value == "pick_problem"
    assert TutorOpeningMode.SOLVE_SINGLE.value == "solve_single"
    assert TutorOpeningMode.EXPLORE_MATERIAL.value == "explore_material"
    assert TutorOpeningMode.UNREADABLE_MATERIAL.value == "unreadable"
    assert TutorOpeningMode.OPEN_QUESTION.value == "open_question"


@pytest.mark.asyncio
async def test_document_index_service_cache_hit():
    doc_id = uuid.uuid4()
    doc = ProjectDocument(
        id=doc_id,
        filename="calculus_worksheet.pdf",
        file_path="https://r2.example.com/calc.pdf",
        size_bytes=10240,
        user_id=uuid.uuid4(),
    )

    cached_payload = {
        "document_id": str(doc_id),
        "filename": "calculus_worksheet.pdf",
        "kind": DocumentKind.WORKSHEET.value,
        "subject": "Mathematics",
        "summary": "Derivative practice",
        "problems": [
            {"number": "1", "label": "Derivative of x^2", "page": 1, "text": "Find d/dx of x^2"},
            {"number": "2", "label": "Derivative of sin(x)", "page": 1, "text": "Find d/dx of sin(x)"},
        ],
        "total_problems": 2,
        "opening_mode": TutorOpeningMode.PICK_PROBLEM.value,
    }

    fp = document_index_service.get_document_fingerprint(doc)
    import json
    await cache_service.set_problem_index(fp, json.dumps(cached_payload))

    # Should return cached payload without calling LLM
    result = await document_index_service.index_document(doc)
    assert result["document_id"] == str(doc_id)
    assert result["kind"] == DocumentKind.WORKSHEET.value
    assert result["total_problems"] == 2
    assert result["opening_mode"] == TutorOpeningMode.PICK_PROBLEM.value

    # Cleanup
    await cache_service.delete_problem_index(fp)


@pytest.mark.asyncio
async def test_document_index_service_extraction_and_classification():
    doc_id = uuid.uuid4()
    doc = ProjectDocument(
        id=doc_id,
        filename="physics_quiz.png",
        file_path="https://r2.example.com/phys.png",
        size_bytes=2048,
        user_id=uuid.uuid4(),
    )

    mock_llm_response = {
        "kind": "worksheet",
        "subject": "Physics",
        "summary": "Newtonian mechanics quiz",
        "problems": [
            {"number": "1", "label": "Calculate acceleration", "page": 1, "text": "A 5kg mass has 20N force applied."}
        ]
    }

    with patch("app.shared.tools.document_tool.extract_text_for_indexing", new_callable=AsyncMock) as mock_extract, \
         patch("app.core.llm.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as mock_llm:
        mock_extract.return_value = ("--- PAGE 1 ---\nProblem 1: A 5kg mass has 20N force applied. Find acceleration.", 1)
        mock_llm.return_value = mock_llm_response

        result = await document_index_service.index_document(doc)
        assert result["kind"] == DocumentKind.WORKSHEET.value
        assert result["total_problems"] == 1
        assert result["opening_mode"] == TutorOpeningMode.SOLVE_SINGLE.value
        assert result["problems"][0]["number"] == "1"

    # Cleanup
    fp = document_index_service.get_document_fingerprint(doc)
    await cache_service.delete_problem_index(fp)


@pytest.mark.asyncio
async def test_document_index_service_unreadable_fallback():
    doc_id = uuid.uuid4()
    doc = ProjectDocument(
        id=doc_id,
        filename="corrupted.pdf",
        file_path="https://r2.example.com/corrupted.pdf",
        size_bytes=50,
        user_id=uuid.uuid4(),
    )

    with patch("app.shared.tools.document_tool.extract_text_for_indexing", new_callable=AsyncMock) as mock_extract:
        mock_extract.return_value = ("", 0)

        result = await document_index_service.index_document(doc)
        assert result["kind"] == DocumentKind.UNREADABLE.value
        assert result["total_problems"] == 0
        assert result["opening_mode"] == TutorOpeningMode.UNREADABLE_MATERIAL.value

    # Cleanup
    fp = document_index_service.get_document_fingerprint(doc)
    await cache_service.delete_problem_index(fp)


@pytest.mark.asyncio
async def test_document_index_service_random_image_not_homework():
    doc_id = uuid.uuid4()
    doc = ProjectDocument(
        id=doc_id,
        filename="funny_cat.jpg",
        file_path="https://r2.example.com/cat.jpg",
        size_bytes=1048576,
        user_id=uuid.uuid4(),
    )

    mock_llm_response = {
        "kind": "not_homework",
        "subject": "Non-Educational",
        "summary": "A close-up photograph of a fluffy ginger cat sleeping on a blue blanket",
        "is_homework": False,
        "problems": []
    }

    with patch("app.shared.tools.document_tool.extract_text_for_indexing", new_callable=AsyncMock) as mock_extract, \
         patch("app.core.llm.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as mock_llm:
        mock_extract.return_value = ("A photograph of a ginger cat sleeping on a blanket.", 1)
        mock_llm.return_value = mock_llm_response

        result = await document_index_service.index_document(doc)
        assert result["kind"] == DocumentKind.NOT_HOMEWORK.value
        assert result["total_problems"] == 0
        assert result["opening_mode"] == TutorOpeningMode.NOT_HOMEWORK.value
        assert "fluffy ginger cat" in result["summary"]

        # Now test session prompt generation for this random image
        session_idx = await document_index_service.get_session_documents_index([doc], active_doc_id=doc_id)
        prompt_ctx = session_idx["prompt_context"]
        assert "NON-HOMEWORK / UNRELATED IMAGE DETECTED" in prompt_ctx
        assert "DO NOT display this image on the board as homework!" in prompt_ctx
        assert "fluffy ginger cat" in prompt_ctx
        assert "Could you please provide your actual homework document" in prompt_ctx

    # Cleanup
    fp = document_index_service.get_document_fingerprint(doc)
    await cache_service.delete_problem_index(fp)


@pytest.mark.asyncio
async def test_get_session_documents_index_prompt_builder():
    doc_id = uuid.uuid4()
    doc = ProjectDocument(
        id=doc_id,
        filename="math_homework.pdf",
        file_path="https://r2.example.com/homework.pdf",
        size_bytes=4096,
        user_id=uuid.uuid4(),
    )

    indexed = {
        "document_id": str(doc_id),
        "filename": "math_homework.pdf",
        "kind": DocumentKind.WORKSHEET.value,
        "subject": "Mathematics",
        "summary": "Integration problems",
        "problems": [
            {"number": "1", "label": "Integrate x*e^x", "page": 1, "text": "Evaluate the integral of x*e^x dx"},
            {"number": "2", "label": "Integrate sin^2(x)", "page": 1, "text": "Evaluate the integral of sin^2(x) dx"},
        ],
        "total_problems": 2,
        "opening_mode": TutorOpeningMode.PICK_PROBLEM.value,
    }

    with patch.object(document_index_service, "index_document", new_callable=AsyncMock) as mock_idx:
        mock_idx.return_value = indexed

        res = await document_index_service.get_session_documents_index([doc], active_doc_id=doc_id)
        assert res["overall_opening_mode"] == TutorOpeningMode.PICK_PROBLEM.value
        prompt_ctx = res["prompt_context"]
        assert "<document_homework_index>" in prompt_ctx
        assert "math_homework.pdf" in prompt_ctx
        assert "Problem 1" in prompt_ctx
        assert "Problem 2" in prompt_ctx
        assert "STEP-BY-STEP SOLVING DISCIPLINE (TRUE PERSONAL TUTOR)" in prompt_ctx
        assert "Which problem would you like to start with" in prompt_ctx


@pytest.mark.asyncio
async def test_get_session_documents_index_ignores_unrelated_math_worksheet_when_session_is_physics():
    math_doc_id = uuid.uuid4()
    math_doc = ProjectDocument(
        id=math_doc_id,
        filename="conversion_graph.webp",
        file_path="https://r2.example.com/conversion.webp",
        size_bytes=2048,
        user_id=uuid.uuid4(),
    )

    indexed_math = {
        "document_id": str(math_doc_id),
        "filename": "conversion_graph.webp",
        "kind": DocumentKind.WORKSHEET.value,
        "subject": "Mathematics",
        "domain": "Mathematics",
        "summary": "Conversion graphs for litres and pints",
        "problems": [
            {"number": "1a", "label": "Fill table", "page": 1, "text": "Fill the table"},
        ],
        "total_problems": 1,
        "opening_mode": TutorOpeningMode.PICK_PROBLEM.value,
    }

    with patch.object(document_index_service, "index_document", new_callable=AsyncMock) as mock_idx:
        mock_idx.return_value = indexed_math

        res = await document_index_service.get_session_documents_index(
            [math_doc],
            active_doc_id=None,
            session_goal="physics",
            session_name="physics"
        )
        assert res["overall_opening_mode"] == TutorOpeningMode.OPEN_QUESTION.value
        assert "OPENING TURN (TOPIC-FIRST SESSION)" in res["prompt_context"]
        assert "unrelated document" in res["prompt_context"]


@pytest.mark.asyncio
async def test_document_tool_honesty_on_query_not_found():
    db = AsyncMock()
    session_id = str(uuid.uuid4())
    doc_id = uuid.uuid4()

    mock_sess = MagicMock(spec=SessionModel)
    mock_sess.id = uuid.UUID(session_id)
    mock_sess.project_id = uuid.uuid4()
    mock_sess.user_id = uuid.uuid4()
    mock_sess.name = "Math"
    mock_sess.learning_goal = "Calculus"

    mock_doc = MagicMock(spec=ProjectDocument)
    mock_doc.id = doc_id
    mock_doc.filename = "worksheet.pdf"
    mock_doc.file_path = "https://r2.example.com/worksheet.pdf"

    # Mock DB returns
    db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: mock_sess)),
        MagicMock(scalars=lambda: MagicMock(all=lambda: [mock_doc])),
        MagicMock(scalars=lambda: MagicMock(first=lambda: None)),  # project
    ]

    with patch("app.shared.tools.document_tool._extract_single_doc", new_callable=AsyncMock) as mock_extract, \
         patch("app.shared.services.document_progress_service.document_progress_service.get_active_document_and_page", new_callable=AsyncMock) as mock_prog, \
         patch("app.shared.services.document_progress_service.document_progress_service.record_active_document_page", new_callable=AsyncMock) as record_page:
        mock_prog.return_value = (mock_doc, 1)
        mock_extract.return_value = (f"{QUERY_NOT_FOUND_MARKER} No pages matching query 'matrix' were found.", None)

        payload, sse = await execute_doc_tool({"query": "matrix"}, db, session_id)
        assert payload["status"] == "not_found"
        assert "No relevant candidate was found" in payload["message"]
        assert "Tell the student honestly" in payload["message"]
        record_page.assert_not_awaited()


@pytest.mark.asyncio
async def test_document_tool_honesty_on_wrong_filename():
    db = AsyncMock()
    session_id = str(uuid.uuid4())
    doc_id = uuid.uuid4()

    mock_sess = MagicMock(spec=SessionModel)
    mock_sess.id = uuid.UUID(session_id)
    mock_sess.project_id = uuid.uuid4()
    mock_sess.user_id = uuid.uuid4()

    mock_doc = MagicMock(spec=ProjectDocument)
    mock_doc.id = doc_id
    mock_doc.filename = "actual_math.pdf"
    mock_doc.file_path = "https://r2.example.com/math.pdf"

    db.execute.side_effect = [
        MagicMock(scalars=lambda: MagicMock(first=lambda: mock_sess)),
        MagicMock(scalars=lambda: MagicMock(all=lambda: [mock_doc])),
    ]

    with patch("app.shared.services.document_progress_service.document_progress_service.get_active_document_and_page", new_callable=AsyncMock) as mock_prog:
        mock_prog.return_value = (mock_doc, 1)

        payload, sse = await execute_doc_tool({"filename": "non_existent_file.pdf"}, db, session_id)
        assert payload["status"] == "not_found"
        assert "No attached document matches 'non_existent_file.pdf'" in payload["message"]
        assert "'actual_math.pdf'" in payload["message"]


@pytest.mark.asyncio
async def test_prompt_builder_personal_tutor_pedagogy():
    db = AsyncMock()
    session_id = str(uuid.uuid4())

    mock_sess = MagicMock(spec=SessionModel)
    mock_sess.id = uuid.UUID(session_id)
    mock_sess.max_time_minutes = 15
    mock_sess.time_consumed_minutes = 2.0
    mock_sess.project = None

    db.execute.return_value = MagicMock(scalars=lambda: MagicMock(first=lambda: mock_sess))

    with patch("app.agents.classroom_agent.services.pipelines.scope_pipeline_service.scope_pipeline_service.get_scope_context", new_callable=AsyncMock) as m_scope, \
         patch("app.agents.classroom_agent.services.pipelines.context_pipeline_service.context_pipeline_service.get_document_context", new_callable=AsyncMock) as m_ctx, \
         patch("app.agents.classroom_agent.services.pipelines.memory_pipeline_service.memory_pipeline_service.get_memory_context", new_callable=AsyncMock) as m_mem, \
         patch("app.agents.classroom_agent.services.pipelines.lesson_plan_pipeline_service.lesson_plan_pipeline_service.get_lesson_plan_context", new_callable=AsyncMock) as m_lp, \
         patch("app.agents.classroom_agent.services.pipelines.persona_pipeline_service.persona_pipeline_service.get_persona_context", new_callable=AsyncMock) as m_per:
        m_scope.return_value = "SCOPE: Math"
        m_ctx.return_value = "DOCS: Available"
        m_mem.return_value = "MEMORY: Initial"
        m_lp.return_value = "LESSON_PLAN: Step 1"
        m_per.return_value = "PERSONA: Encouraging"

        prompt = await tutor_prompt_builder.build_system_prompt(db, session_id)

        # Assert key personal tutor instructions
        assert "AUTONOMOUS AGENT MANDATE (NOT A PASSIVE CHATBOT)" in prompt
        assert "ABSOLUTE HONESTY & ZERO HALLUCINATION" in prompt
        assert "THE 4-TIER HINT LADDER POLICY" in prompt
        assert "DYNAMIC TURN DISPATCH" in prompt


@pytest.mark.asyncio
async def test_professional_enums_and_aliases():
    from app.common.enums import StudyMaterialKind, TutorInteractionStrategy

    assert StudyMaterialKind.EXERCISE_SHEET.value == "exercise_sheet"
    assert StudyMaterialKind.REFERENCE_TEXT.value == "reference_text"
    assert StudyMaterialKind.STUDY_NOTES.value == "study_notes"
    assert StudyMaterialKind.UNRELATED_ASSET.value == "unrelated_asset"
    assert StudyMaterialKind.UNREADABLE_ASSET.value == "unreadable_asset"

    # Legacy aliases
    assert StudyMaterialKind.WORKSHEET.value == "worksheet"
    assert StudyMaterialKind.NOT_HOMEWORK.value == "not_homework"

    assert TutorInteractionStrategy.SELECT_TASK.value == "select_task"
    assert TutorInteractionStrategy.RESOLVE_TASK.value == "resolve_task"
    assert TutorInteractionStrategy.EXPLORE_MATERIAL.value == "explore_material"
    assert TutorInteractionStrategy.UNRELATED_ASSET.value == "unrelated_asset"
    assert TutorInteractionStrategy.OPEN_CONSULTATION.value == "open_consultation"


@pytest.mark.asyncio
async def test_document_index_service_discipline_agnostic_law():
    """Verify document indexing operates dynamically across non-STEM disciplines like Law."""
    from app.common.enums import StudyMaterialKind, TutorInteractionStrategy

    doc_id = uuid.uuid4()
    doc = ProjectDocument(
        id=doc_id,
        filename="constitutional_law_torts.pdf",
        file_path="https://r2.example.com/law.pdf",
        size_bytes=8192,
        user_id=uuid.uuid4(),
    )

    mock_llm_response = {
        "kind": "worksheet",
        "material_kind": "exercise_sheet",
        "subject": "Constitutional Law",
        "summary": "Case analysis and tort liabilities essay questions",
        "has_actionable_tasks": True,
        "problems": [
            {
                "number": "Case 1",
                "label": "Duty of care in negligence",
                "page": 2,
                "text": "Analyze whether the defendant breached the standard of care under tort doctrine."
            }
        ]
    }

    with patch("app.shared.tools.document_tool.extract_text_for_indexing", new_callable=AsyncMock) as mock_extract, \
         patch("app.core.llm.llm_service.generate_json_from_prompt", new_callable=AsyncMock) as mock_llm:
        mock_extract.return_value = ("Case 1: Analyze whether the defendant breached duty of care.", 1)
        mock_llm.return_value = mock_llm_response

        result = await document_index_service.index_document(doc)
        assert result["material_kind"] == StudyMaterialKind.EXERCISE_SHEET.value
        assert result["domain"] == "Constitutional Law"
        assert result["total_tasks"] == 1
        assert result["tasks"][0]["identifier"] == "Case 1"
        assert result["strategy"] == TutorInteractionStrategy.RESOLVE_TASK.value

    # Cleanup
    fp = document_index_service.get_document_fingerprint(doc)
    await cache_service.delete_problem_index(fp)


@pytest.mark.asyncio
async def test_dynamic_document_orchestrator_discipline_agnostic():
    """Verify document orchestrator dynamically matches documents across any academic domain without hardcoding."""
    from app.shared.services.document_orchestrator_service import document_orchestrator

    doc_law = ProjectDocument(
        id=uuid.uuid4(),
        filename="constitutional_law_torts.pdf",
        file_path="https://r2.example.com/law.pdf",
        size_bytes=5000,
        user_id=uuid.uuid4()
    )
    doc_med = ProjectDocument(
        id=uuid.uuid4(),
        filename="pharmacology_antibiotics.pdf",
        file_path="https://r2.example.com/med.pdf",
        size_bytes=6000,
        user_id=uuid.uuid4()
    )

    docs = [doc_law, doc_med]

    # Test Law query dynamically matches Law doc
    match_law = document_orchestrator.match_document_to_intent(docs, "Let's review the torts standard of care question")
    assert match_law is not None
    assert match_law.id == doc_law.id

    # Test Medicine query dynamically matches Medicine doc
    match_med = document_orchestrator.match_document_to_intent(docs, "Explain the pharmacology mechanism of antibiotics")
    assert match_med is not None
    assert match_med.id == doc_med.id


@pytest.mark.asyncio
async def test_zero_document_algorithm_and_pedagogy_modes():
    """Verify enums and prompt builder for sessions without documents (zero-doc algorithm)."""
    from app.common.enums import SessionPedagogyMode, RelatedContextKind, TutorInteractionStrategy, BoardItemContentType

    assert SessionPedagogyMode.DOCUMENT_GUIDED.value == "document_guided"
    assert SessionPedagogyMode.SYLLABUS_DIRECTED.value == "syllabus_directed"
    assert SessionPedagogyMode.OPEN_CONSULTATION.value == "open_consultation"
    assert SessionPedagogyMode.ADAPTIVE_PRACTICE.value == "adaptive_practice"

    assert RelatedContextKind.NO_CONTEXT.value == "no_context"
    assert BoardItemContentType.TEXT.value == "text"
    assert BoardItemContentType.JSON_CHART.value == "json_chart"
    assert BoardItemContentType.MERMAID_DIAGRAM.value == "mermaid_diagram"

    assert TutorInteractionStrategy.DELIVER_LESSON.value == "deliver_lesson"
    assert TutorInteractionStrategy.RESOLVE_CONCEPT.value == "resolve_concept"
    assert TutorInteractionStrategy.RESOLVE_PROBLEM.value == "resolve_problem"

    # Verify Prompt Builder contains zero-doc algorithm instructions
    db = AsyncMock()
    session_id = str(uuid.uuid4())

    mock_sess = MagicMock(spec=SessionModel)
    mock_sess.id = uuid.UUID(session_id)
    mock_sess.max_time_minutes = 20
    mock_sess.time_consumed_minutes = 0.0
    mock_sess.project = None

    db.execute.return_value = MagicMock(scalars=lambda: MagicMock(first=lambda: mock_sess))

    with patch("app.agents.classroom_agent.services.pipelines.scope_pipeline_service.scope_pipeline_service.get_scope_context", new_callable=AsyncMock) as m_scope, \
         patch("app.agents.classroom_agent.services.pipelines.context_pipeline_service.context_pipeline_service.get_document_context", new_callable=AsyncMock) as m_ctx, \
         patch("app.agents.classroom_agent.services.pipelines.memory_pipeline_service.memory_pipeline_service.get_memory_context", new_callable=AsyncMock) as m_mem, \
         patch("app.agents.classroom_agent.services.pipelines.lesson_plan_pipeline_service.lesson_plan_pipeline_service.get_lesson_plan_context", new_callable=AsyncMock) as m_lp, \
         patch("app.agents.classroom_agent.services.pipelines.persona_pipeline_service.persona_pipeline_service.get_persona_context", new_callable=AsyncMock) as m_per:
        m_scope.return_value = "SCOPE: Theoretical Physics"
        m_ctx.return_value = ""  # ZERO DOCUMENTS ATTACHED
        m_mem.return_value = ""
        m_lp.return_value = "LESSON_PLAN: Step 1: Special Relativity Postulates"
        m_per.return_value = "PERSONA: Analytical & Warm"

        prompt = await tutor_prompt_builder.build_system_prompt(db, session_id)

        assert "SESSIONS WITHOUT DOCUMENTS (ZERO ATTACHED ASSETS — SYLLABUS & FIRST-PRINCIPLES ALGO)" in prompt
        assert "MANDATORY BLACKBOARD INITIALIZATION (ZERO-EMPTY-BOARD POLICY)" in prompt
        assert "THE 4-STEP STRUCTURED PROBLEM-SOLVING DISCIPLINE (ON THE BOARD)" in prompt
        assert "AUTONOMOUS SYLLABUS PROGRESSION" in prompt



