import pytest
from unittest.mock import AsyncMock, patch
from app.agents.classroom_agent.services.hydration.config_resolver import resolve_temperature
from app.shared.services.cache_service import cache_service


@pytest.mark.asyncio
async def test_resolve_temperature_non_math_collocations():
    """Ensures common non-math uses of words like solve, integral, proof do NOT drop to 0.2."""
    non_math_prompts = [
        "How can two team members solve a conflict professionally?",
        "This theme is integral to the plot of Macbeth.",
        "We are developing a proof of concept for our new mobile app.",
        "She is living proof that perseverance pays off.",
        "The prosecution carries the burden of proof in criminal trials.",
        "How do you derive satisfaction from creative writing?",
    ]
    for prompt in non_math_prompts:
        temp = await resolve_temperature(None, "dummy-session-id", prompt)
        assert temp == 0.7, f"Expected 0.7 for non-math prompt '{prompt}', got {temp}"


@pytest.mark.asyncio
async def test_resolve_temperature_math_structures_and_keywords():
    """Ensures true math problems and keywords resolve to 0.2."""
    math_prompts = [
        "Can you solve x^2 - 5x + 6 = 0?",
        "Calculate the derivative of f(x) = 3x^2 + 2x",
        "Find the integral of sin(x) dx",
        "Can you solve problem 3 step by step?",
        "Simplify the algebraic fraction (x^2 - 1)/(x - 1)",
    ]
    for prompt in math_prompts:
        temp = await resolve_temperature(None, "dummy-session-id", prompt)
        assert temp == 0.2, f"Expected 0.2 for math prompt '{prompt}', got {temp}"


@pytest.mark.asyncio
async def test_resolve_temperature_multilingual_keywords():
    """Ensures multilingual math keywords in Arabic, Spanish, French, and German resolve to 0.2."""
    multilingual_math_prompts = [
        ("Arabic", "احسب مشتقة الدالة التربيعية"),
        ("Arabic", "ما هي معادلة الدائرة؟"),
        ("Spanish", "Por favor calcular la derivada de f(x)"),
        ("Spanish", "Cómo simplificar esta ecuación"),
        ("French", "Calculer l'intégrale de cette fonction"),
        ("French", "Résoudre l'équation suivante"),
        ("German", "Bitte berechnen Sie die Ableitung von x^3"),
        ("German", "Wie kann man diese Gleichung vereinfachen"),
    ]
    for lang, prompt in multilingual_math_prompts:
        temp = await resolve_temperature(None, "dummy-session-id", prompt)
        assert temp == 0.2, f"Expected 0.2 for {lang} prompt '{prompt}', got {temp}"


@pytest.mark.asyncio
async def test_resolve_temperature_turn_after_solve_problem():
    """Ensures that the turn immediately after solve_problem runs at 0.2, then reverts."""
    session_id = "test-solve-problem-turn-session"
    # Seed last_tool in cache
    await cache_service.set(f"session:{session_id}:last_tool", "solve_problem", expire=60)

    # Next conversational turn should get 0.2 because solve_problem just completed
    temp_after_solve = await resolve_temperature(None, session_id, "That makes sense, what do you think?")
    assert temp_after_solve == 0.2, f"Expected 0.2 after solve_problem, got {temp_after_solve}"

    # Cache should now be consumed / cleared, so subsequent conversational turn gets 0.7
    temp_subsequent = await resolve_temperature(None, session_id, "Tell me more about the general context")
    assert temp_subsequent == 0.7, f"Expected 0.7 on subsequent turn, got {temp_subsequent}"
