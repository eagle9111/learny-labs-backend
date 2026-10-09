import pytest
from app.shared.services.math_problem_detector import detect_math_problem
from app.common.enums import ProblemType


def test_detect_algebraic_equations():
    cases = [
        ("solve x^2 - 5x + 6 = 0", True, ProblemType.ALGEBRAIC_EQUATION, "x"),
        ("2x + 7 = 15", True, ProblemType.ALGEBRAIC_EQUATION, "x"),
        ("find roots for 3t^2 - 12 = 0", True, ProblemType.ALGEBRAIC_EQUATION, "t"),
        ("y^2 = 16", True, ProblemType.ALGEBRAIC_EQUATION, "y"),
    ]
    for prompt, expected_is_math, expected_type, expected_var in cases:
        res = detect_math_problem(prompt)
        assert res.is_math == expected_is_math, f"Failed for {prompt}"
        assert res.problem_type == expected_type, f"Type mismatch for {prompt}: {res.problem_type}"
        assert res.variable == expected_var, f"Var mismatch for {prompt}: {res.variable}"


def test_detect_calculus_derivatives():
    cases = [
        ("what is the derivative of sin(x)*e^x", True, ProblemType.CALCULUS_DERIVATIVE),
        ("find derivative of 3x^2 + 5x", True, ProblemType.CALCULUS_DERIVATIVE),
        ("d/dx (x^3 - 2x)", True, ProblemType.CALCULUS_DERIVATIVE),
        ("differentiate x*ln(x)", True, ProblemType.CALCULUS_DERIVATIVE),
    ]
    for prompt, expected_is_math, expected_type in cases:
        res = detect_math_problem(prompt)
        assert res.is_math == expected_is_math, f"Failed for {prompt}"
        assert res.problem_type == expected_type, f"Type mismatch for {prompt}"


def test_detect_calculus_integrals():
    cases = [
        ("integral of 3x^2 dx", True, ProblemType.CALCULUS_INTEGRAL),
        ("integrate cos(x)", True, ProblemType.CALCULUS_INTEGRAL),
        ("find antiderivative of 1/x", True, ProblemType.CALCULUS_INTEGRAL),
    ]
    for prompt, expected_is_math, expected_type in cases:
        res = detect_math_problem(prompt)
        assert res.is_math == expected_is_math, f"Failed for {prompt}"
        assert res.problem_type == expected_type, f"Type mismatch for {prompt}"


def test_detect_simplification_and_eval():
    res1 = detect_math_problem("simplify (x^2 - 4)/(x - 2)")
    assert res1.is_math is True
    assert res1.problem_type == ProblemType.SIMPLIFICATION

    res2 = detect_math_problem("factor x^2 - 9")
    assert res2.is_math is True
    assert res2.problem_type == ProblemType.SIMPLIFICATION

    res3 = detect_math_problem("calculate 25 * 4 + 18 / 2")
    assert res3.is_math is True


def test_negative_cases_ignore_conceptual_and_conversational():
    non_math_prompts = [
        "What is a derivative?",
        "Can you explain how integrals work in real life?",
        "Why do we need quadratic equations?",
        "Hi tutor, good morning!",
        "I don't get it, can you rephrase?",
        "Tell me about the history of calculus",
        "Explain what slope means",
    ]
    for prompt in non_math_prompts:
        res = detect_math_problem(prompt)
        assert res.is_math is False, f"Expected non-math for: '{prompt}'"
