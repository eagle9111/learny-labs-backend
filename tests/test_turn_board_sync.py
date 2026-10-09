import pytest
import re
from app.agents.classroom_agent.services.board_content_normalizer import normalize_table_content, _parse_markdown_table
from app.shared.services.tts_service import clean_markdown_for_tts

def test_markdown_table_divider_with_commas_and_colons():
    raw_md = (
        "| Topic | What you'll learn |\n"
        "|:, |:, |\n"
        "| Calculus | Mastering derivatives and integrals to understand change. |\n"
        "| Algebra | Solving complex equations and understanding functions. |"
    )
    parsed = _parse_markdown_table(raw_md)
    assert parsed is not None
    headers, rows = parsed
    assert headers == ["Topic", "What you'll learn"]
    assert len(rows) == 2
    assert rows[0] == ["Calculus", "Mastering derivatives and integrals to understand change."]
    assert rows[1] == ["Algebra", "Solving complex equations and understanding functions."]

def test_tts_cleaner_strips_markdown_tables_cleanly():
    spoken_text = (
        "Great! Let's dive into the world of mathematics. Since your goal is to \"solve math,\" we can explore a wide range of topics. "
        "Here are a few ways we can get started: "
        "| Topic | What you'll learn | |:, |:, | "
        "| Calculus | Mastering derivatives and integrals to understand change. | "
        "| Algebra | Solving complex equations and understanding functions. | "
        "Which of these areas would you like to start with today?"
    )
    cleaned = clean_markdown_for_tts(spoken_text)
    # The table pipes and column headers must NOT be present in spoken speech
    assert "|" not in cleaned
    assert "Calculus" not in cleaned  # in the table, not in conversational text
    assert "Great! Let's dive into the world of mathematics" in cleaned
    assert "Which of these areas would you like to start with today?" in cleaned

def test_table_extraction_from_tutor_speech():
    speech = (
        "Great! Let's dive into the world of mathematics. Since your goal is to \"solve math,\" we can explore a wide range of topics. "
        "Here are a few ways we can get started: | Topic | What you'll learn | |:, |:, | | Calculus | Mastering derivatives and integrals to understand change. | | Algebra | Solving complex equations and understanding functions. | | Geometry & Trigonometry | Unlocking the secrets of shapes, angles, and triangles. | | Statistics & Probability | Analyzing data and predicting outcomes in the real world. | Which of these areas would you like to start with today?"
    )
    parsed = _parse_markdown_table(speech)
    assert parsed is not None
    headers, rows = parsed
    assert headers == ["Topic", "What you'll learn"]
    assert len(rows) == 4
    assert rows[0][0] == "Calculus"
    assert rows[1][0] == "Algebra"

    normalized = normalize_table_content(speech)
    assert '"columns": ["Topic", "What you\'ll learn"]' in normalized
    assert "Calculus" in normalized
    assert "Algebra" in normalized

def test_turn_board_pipeline_skips_when_student_shares_materials():
    from app.agents.classroom_agent.services.pipelines.turn_board_pipeline_service import TurnBoardPipelineService
    
    # When student shares or asks to solve, pipeline must yield to primary tutor tools
    p1 = "Okay. Let's continue. I shared for you the thing we need to solve."
    assert TurnBoardPipelineService.is_eligible_prompt(p1, is_system_event=False) is False

    p2 = "Here is my homework sheet, please solve problem 1"
    assert TurnBoardPipelineService.is_eligible_prompt(p2, is_system_event=False) is False

    p3 = "رفعت لك مسألة الواجب لنحلها"
    assert TurnBoardPipelineService.is_eligible_prompt(p3, is_system_event=False) is False

    # Normal conversational turns should still be eligible
    p4 = "I want to focus on calculus today"
    assert TurnBoardPipelineService.is_eligible_prompt(p4, is_system_event=False) is True

def test_document_orchestrator_boosts_shared_uploads():
    import uuid
    from unittest.mock import MagicMock
    from app.shared.services.document_orchestrator_service import document_orchestrator

    doc_img = MagicMock()
    doc_img.id = uuid.uuid4()
    doc_img.filename = "WhatsApp Image 2026-10-04 at 2.06.05 PM.webp"

    doc_pdf = MagicMock()
    doc_pdf.id = uuid.uuid4()
    doc_pdf.filename = "ثورة دونالد ترامب_40_pages-1-20.pdf"

    docs = [doc_img, doc_pdf]
    matched = document_orchestrator.match_document_to_intent(
        documents=docs,
        user_message="Okay. Let's continue. I shared for you the thing we need to solve.",
        active_doc=doc_pdf
    )
    assert matched is not None
    assert matched.id == doc_img.id

