"""
Unit and Integration Tests for Mastery Engine Service.
Validates Bayesian Knowledge Tracing (BKT), Spaced Repetition (FSRS/SM-2),
DAG Prerequisite checking, and Relational Misconception tracking.
"""

import uuid
import pytest
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch, MagicMock

from app.shared.services.mastery_engine_service import (
    update_bkt_probability,
    compute_spaced_repetition_schedule,
    mastery_engine_service,
)
from app.agents.classroom_agent.services.pipelines.memory_pipeline_service import memory_pipeline_service
from app.models.session_memory import SessionMemory


def test_bkt_probability_progression_and_decay():
    # Initial prior
    p0 = 0.10

    # Consecutive correct answers should strictly increase mastery probability
    p1 = update_bkt_probability(p0, is_correct=True)
    assert p1 > p0
    p2 = update_bkt_probability(p1, is_correct=True)
    assert p2 > p1
    p3 = update_bkt_probability(p2, is_correct=True)
    assert p3 > p2
    assert p3 >= 0.75  # approaching or exceeding mastery

    # Incorrect answer should significantly reduce probability
    p_fall = update_bkt_probability(p3, is_correct=False)
    assert p_fall < p3

    # Clamping boundaries
    assert update_bkt_probability(0.001, is_correct=False) >= 0.01
    assert update_bkt_probability(0.999, is_correct=True) <= 0.99


def test_spaced_repetition_scheduling():
    init_stab = 1.0
    init_diff = 5.0
    init_streak = 0

    # Correct response
    stab_1, diff_1, streak_1, due_1 = compute_spaced_repetition_schedule(
        init_stab, init_diff, init_streak, is_correct=True
    )
    assert stab_1 > init_stab
    assert streak_1 == 1
    assert diff_1 <= init_diff
    assert due_1 > datetime.now(timezone.utc).replace(tzinfo=None)

    # Failed response resets streak and shrinks stability
    stab_fail, diff_fail, streak_fail, due_fail = compute_spaced_repetition_schedule(
        stab_1, diff_1, streak_1, is_correct=False
    )
    assert streak_fail == 0
    assert stab_fail < stab_1
    assert diff_fail > diff_1


@pytest.mark.asyncio
async def test_prerequisite_traversal_logic():
    user_id = uuid.uuid4()
    concept_id = uuid.uuid4()
    prereq_id = uuid.uuid4()

    mock_db = AsyncMock()

    # Prerequisite concept object
    mock_prereq_concept = MagicMock()
    mock_prereq_concept.id = prereq_id
    mock_prereq_concept.name = "Chain Rule"

    mock_edge = MagicMock()
    mock_edge.prerequisite = mock_prereq_concept

    # Scenario 1: Prerequisite not yet mastered (p_mastery = 0.35 < 0.70)
    mock_mastery_rec = MagicMock()
    mock_mastery_rec.p_mastery = 0.35

    mock_edge_res = MagicMock()
    mock_edge_res.scalars.return_value.all.return_value = [mock_edge]

    mock_m_res = MagicMock()
    mock_m_res.scalars.return_value.first.return_value = mock_mastery_rec

    mock_db.execute.side_effect = [mock_edge_res, mock_m_res]

    res_unmet = await mastery_engine_service.check_prerequisites_mastery(
        mock_db, user_id, concept_id, required_mastery=0.70
    )
    assert res_unmet["ready"] is False
    assert len(res_unmet["missing_prerequisites"]) == 1
    assert res_unmet["missing_prerequisites"][0]["name"] == "Chain Rule"
    assert res_unmet["missing_prerequisites"][0]["current_p_mastery"] == 0.35

    # Scenario 2: Prerequisite mastered (p_mastery = 0.85 >= 0.70)
    mock_mastery_rec.p_mastery = 0.85
    mock_db.execute.side_effect = [mock_edge_res, mock_m_res]

    res_met = await mastery_engine_service.check_prerequisites_mastery(
        mock_db, user_id, concept_id, required_mastery=0.70
    )
    assert res_met["ready"] is True
    assert len(res_met["missing_prerequisites"]) == 0


def test_memory_pipeline_with_learner_model_and_misconceptions():
    mem = SessionMemory(
        topics_mastered="Limits, Continuous Functions",
        topics_pending="Derivatives",
        quiz_total=5,
        quiz_correct=4,
        summary="Student made rapid progress on fundamental limits."
    )

    due_reviews = [
        {"concept_name": "Trigonometric Limits", "p_mastery": 0.55, "streak": 2}
    ]
    relational_misconceptions = [
        {"name": "Sign Error in Quotient Rule", "description": "Swapped numerator terms in (u/v)'", "occurrence_count": 2}
    ]

    prompt_str = memory_pipeline_service.build_memory_prompt(
        mem,
        due_reviews=due_reviews,
        relational_misconceptions=relational_misconceptions
    )

    assert "SESSION MEMORY:" in prompt_str
    assert "Topics Mastered: Limits, Continuous Functions" in prompt_str
    assert "80% (4/5 correct)" in prompt_str
    assert "PERSISTENT STUDENT MISCONCEPTIONS:" in prompt_str
    assert "Sign Error in Quotient Rule" in prompt_str
    assert "SPACED REPETITION WARMUP DUE" in prompt_str
    assert "Trigonometric Limits (BKT Mastery: 55%, Streak: 2)" in prompt_str
