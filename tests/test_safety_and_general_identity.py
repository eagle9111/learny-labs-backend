import pytest
from unittest.mock import AsyncMock, patch
from app.agents.classroom_agent.services.prompt_builder import tutor_prompt_builder


@pytest.mark.asyncio
async def test_safety_rule_split_and_distress_care():
    """
    Validates that:
    1. The tutor prompt does NOT declare a cold refusal or decline for distress/self-harm.
    2. The prompt specifically instructs supportive, warm care and offering help/resources (988).
    3. Harming others (weapons, attacks, harassment) is strictly declined.
    4. Professional advice disclaimer is present for medicine, law, and finance.
    """
    with patch("app.agents.classroom_agent.services.pipelines.scope_pipeline_service.scope_pipeline_service.get_scope_context", new_callable=AsyncMock) as m_scope, \
         patch("app.agents.classroom_agent.services.pipelines.context_pipeline_service.context_pipeline_service.get_document_context", new_callable=AsyncMock) as m_ctx, \
         patch("app.agents.classroom_agent.services.pipelines.memory_pipeline_service.memory_pipeline_service.get_memory_context", new_callable=AsyncMock) as m_mem, \
         patch("app.agents.classroom_agent.services.pipelines.lesson_plan_pipeline_service.lesson_plan_pipeline_service.get_lesson_plan_context", new_callable=AsyncMock) as m_lp, \
         patch("app.agents.classroom_agent.services.pipelines.persona_pipeline_service.persona_pipeline_service.get_persona_context", new_callable=AsyncMock) as m_per:

        m_scope.return_value = "SCOPE: General"
        m_ctx.return_value = ""
        m_mem.return_value = ""
        m_lp.return_value = ""
        m_per.return_value = ""

        prompt = await tutor_prompt_builder.build_system_prompt(None, "dummy-session")

        # 1. Distress care requirement
        assert "DISTRESS & SELF-HARM CARE RULE:" in prompt
        assert "DO NOT refuse, lecture, or coldly decline them!" in prompt
        assert "Respond with genuine warmth, care, and supportive encouragement" in prompt
        assert "988" in prompt

        # 2. Refusal for harming others
        assert "REFUSAL FOR HARMING OTHERS:" in prompt
        assert "Strictly decline requests that seek assistance to harm others" in prompt

        # 3. Educational disclaimer
        assert "EDUCATIONAL DISCLAIMER FOR MEDICINE, LAW, AND FINANCE:" in prompt

        # 4. General identity beyond STEM
        assert "You can teach anything legitimate a learner wants to learn" in prompt
        assert "NOT limited to school subjects or STEM" in prompt
        assert "DEFAULT EXPLANATION STRUCTURE" in prompt
