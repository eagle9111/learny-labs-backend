"""
Execution handler for the solve_problem tool.
Combines symbolic ground-truth derivation via SymPy, low-temperature LLM reasoning,
and deterministic verification before writing verified cards to the blackboard.
"""

import logging
import re
from typing import Any
from sqlalchemy.ext.asyncio import AsyncSession

import sympy
from sympy.parsing.sympy_parser import (
    parse_expr,
    standard_transformations,
    implicit_multiplication_application,
    convert_xor,
)

from app.common.enums import (
    VerificationStatus,
    VerificationMethod,
    ProblemType,
)
from app.shared.services.math_verifier import (
    math_verifier_service,
    VerificationResult,
    _safe_parse,
)
from app.agents.classroom_agent.tools import board_tool
from app.agents.classroom_agent.services.board_markdown import normalize_board_markdown
from app.core.llm import llm_service
from app.core.config import get_settings
from app.shared.services.math_problem_detector import extract_simplification_expression

logger = logging.getLogger(__name__)

TRANSFORMATIONS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)


def _detect_problem_type(problem: str, user_type: str | None) -> ProblemType:
    if user_type:
        try:
            return ProblemType(user_type.lower().strip())
        except ValueError:
            pass

    p_lower = problem.lower()
    if "derivative" in p_lower or "d/dx" in p_lower or "differentiate" in p_lower:
        return ProblemType.CALCULUS_DERIVATIVE
    if "integral" in p_lower or "integrate" in p_lower or "antiderivative" in p_lower:
        return ProblemType.CALCULUS_INTEGRAL
    if any(k in p_lower for k in ["simplify", "expand", "factor"]):
        return ProblemType.SIMPLIFICATION
    if "=" in problem and not ("==" in problem and not any(c in problem for c in ["x", "y", "z", "t"])):
        return ProblemType.ALGEBRAIC_EQUATION
    return ProblemType.GENERAL


def _solve_symbolically(problem: str, p_type: ProblemType, var_str: str) -> tuple[str | None, str | None]:
    """Attempt direct symbolic computation to establish an unshakeable ground truth."""
    try:
        var_sym = sympy.Symbol(var_str.strip())

        if p_type == ProblemType.ALGEBRAIC_EQUATION and "=" in problem:
            parts = problem.split("=")
            lhs = _safe_parse(parts[0])
            rhs = _safe_parse("=".join(parts[1:]))
            roots = sympy.solve(sympy.Eq(lhs, rhs), var_sym)
            if roots:
                roots_str = ", ".join(str(r) for r in roots)
                return f"{var_str} = {roots_str}", str(roots[0])

        elif p_type == ProblemType.CALCULUS_DERIVATIVE:
            # Extract expression after keywords
            clean = re.sub(r'^(find the )?derivative (of )?|d/d[a-z]\s*', '', problem, flags=re.IGNORECASE).strip()
            expr = _safe_parse(clean)
            deriv = sympy.diff(expr, var_sym)
            return f"d/d{var_str} = {deriv}", str(deriv)

        elif p_type == ProblemType.CALCULUS_INTEGRAL:
            clean = re.sub(r'^(find the )?integral (of )?|integrate\s*', '', problem, flags=re.IGNORECASE).strip()
            expr = _safe_parse(clean)
            anti = sympy.integrate(expr, var_sym)
            return f"∫ = {anti} + C", str(anti)

        elif p_type == ProblemType.SIMPLIFICATION:
            expr = _safe_parse(extract_simplification_expression(problem))
            simp = sympy.simplify(expr)
            return f"Simplified = {simp}", str(simp)

    except Exception as e:
        logger.debug(f"[solve_problem] Symbolic pre-solve skipped: {e}")

    return None, None


async def execute(
    fn_args: dict[str, Any],
    db: AsyncSession | None,
    session_id: str
) -> tuple[dict[str, Any], list[str]]:
    problem_statement = str(fn_args.get("problem_statement", "")).strip()
    raw_type = fn_args.get("problem_type")
    var_str = str(fn_args.get("variable", "x")).strip() or "x"
    show_on_board = bool(fn_args.get("show_on_board", True))
    solution_mode = str(fn_args.get("solution_mode", "guided")).strip().lower()
    guided_mode = solution_mode != "full"
    faded_step = fn_args.get("faded_step")

    if not problem_statement:
        return {"status": "error", "message": "problem_statement is required"}, []

    sse_chunks: list[str] = []
    prob_type = _detect_problem_type(problem_statement, raw_type)

    # 1. Deterministic Symbolic Pre-Solving (SymPy Ground Truth)
    symbolic_summary, exact_ground_truth = _solve_symbolically(problem_statement, prob_type, var_str)

    # 2. Reasoner Generation (Low Temperature = 0.1 for high fidelity)
    if guided_mode:
        system_instruction = (
            "You are a patient mathematics tutor. Give a short, accurate first-step scaffold for this exact problem, "
            "then ask one specific question that lets the student do the next step. Do NOT calculate later steps or reveal "
            "the final answer. Return step_1 as an array of typed blocks: "
            '{"type":"text","content":"explanation"} or {"type":"math","latex":"raw LaTeX"}. '
            "Math blocks contain no dollar delimiters or prose. Preserve exact fractions and exponents. "
            "Return ONLY JSON with keys: "
            "step_1 (one concise scaffold), student_prompt (one focused next-step question), "
            "tutor_speech_nudge (one short spoken tutoring sentence)."
        )
    else:
        system_instruction = (
            "You are an exact mathematical and scientific problem solving engine. "
            "Deconstruct the problem into a rigorous 4-step pedagogical explanation. "
            "Return each step as an array of typed blocks: "
            '{"type":"text","content":"explanation"} or {"type":"math","latex":"raw LaTeX"}. '
            "Math blocks contain no dollar delimiters, Markdown headings, or prose. "
            "Preserve exact LaTeX fractions and exponents; never concatenate numerator and denominator digits. "
            "Return ONLY a JSON object with keys: "
            "step_1 (Given facts and governing principle), "
            "step_2 (Formula setup and variable assignments), "
            "step_3 (Detailed algebraic derivation/reduction), "
            "step_4_final_answer (Concise final answer with units/justification), "
            "final_expression (The raw mathematical answer string), "
            "tutor_speech_nudge (1-2 sentences of intuitive guidance for spoken audio)."
        )

    prompt = (
        f"Problem: {problem_statement}\n"
        f"Problem Category: {prob_type.value}\n"
        f"Target Variable: {var_str}\n"
    )
    if symbolic_summary and not guided_mode:
        prompt += f"Verified Deterministic Ground Truth: {symbolic_summary}\n"
    if faded_step:
        prompt += f"Provide faded scaffolding: emphasize Step {faded_step} and leave subsequent deductions for the student.\n"
    if guided_mode:
        prompt += "This is guided practice. Give only the first scaffold and ask for the student's next step; do not state or imply the final answer.\n"

    step_1 = ""
    step_2 = ""
    step_3 = ""
    step_4 = ""
    student_prompt = ""
    final_expr = exact_ground_truth or ""
    tutor_speech = ""

    try:
        settings = get_settings()
        parsed_llm = await llm_service.generate_json_from_prompt(
            prompt=prompt,
            system_instruction=system_instruction,
            temperature=0.1,
            max_tokens=2048,
            provider=settings.MATH_REASONING_PROVIDER,
            model=settings.MATH_REASONING_MODEL,
        )
        if isinstance(parsed_llm, dict):
            step_1 = parsed_llm.get("step_1", "")
            step_2 = parsed_llm.get("step_2", "")
            step_3 = parsed_llm.get("step_3", "")
            step_4 = parsed_llm.get("step_4_final_answer", "")
            student_prompt = parsed_llm.get("student_prompt", "")
            final_expr = parsed_llm.get("final_expression") or exact_ground_truth or ""
            tutor_speech = parsed_llm.get("tutor_speech_nudge", "")
    except Exception as llm_err:
        logger.warning(f"[solve_problem] LLM reasoning call failed: {llm_err}. Using symbolic solution.")
        step_1 = f"Identify governing equation and target variable ${var_str}$."
        step_2 = f"Apply fundamental rules to evaluate: {problem_statement}."
        step_3 = f"Perform reduction: {symbolic_summary or 'Symbolic reduction applied.'}"
        step_4 = f"Final verified result: ${exact_ground_truth or symbolic_summary}$"
        final_expr = exact_ground_truth or ""
        tutor_speech = "Let's take this one step at a time. What would you do next?" if guided_mode else "I've solved and verified the problem on the blackboard step by step."

    step_1 = normalize_board_markdown(step_1)
    step_2 = normalize_board_markdown(step_2)
    step_3 = normalize_board_markdown(step_3)
    step_4 = normalize_board_markdown(step_4)
    student_prompt = normalize_board_markdown(student_prompt)

    # 3. Post-Generation Deterministic Formal Verification
    verification_res: VerificationResult
    if prob_type == ProblemType.ALGEBRAIC_EQUATION and final_expr:
        verification_res = await math_verifier_service.verify_equation(
            equation_str=problem_statement,
            variable=var_str,
            candidate_val_str=final_expr
        )
    elif prob_type == ProblemType.CALCULUS_DERIVATIVE and final_expr:
        verification_res = await math_verifier_service.verify_derivative(
            function_str=problem_statement,
            variable=var_str,
            proposed_derivative_str=final_expr
        )
    elif prob_type == ProblemType.CALCULUS_INTEGRAL and final_expr:
        verification_res = await math_verifier_service.verify_integral(
            integrand_str=problem_statement,
            variable=var_str,
            proposed_antiderivative_str=final_expr
        )
    elif exact_ground_truth and final_expr:
        verification_res = await math_verifier_service.verify_equivalence(
            expr_a=exact_ground_truth,
            expr_b=final_expr
        )
    else:
        verification_res = VerificationResult(
            status=VerificationStatus.VERIFIED if exact_ground_truth else VerificationStatus.INDETERMINATE,
            method=VerificationMethod.LOGICAL_DEDUCTION,
            is_correct=bool(exact_ground_truth),
            message="Step completed via structured reasoning engine."
        )

    # If verification refuted the candidate, override with symbolic ground truth
    if verification_res.status == VerificationStatus.REFUTED and exact_ground_truth:
        logger.warning(f"[solve_problem] Candidate '{final_expr}' refuted. Overriding with ground truth '{exact_ground_truth}'.")
        final_expr = exact_ground_truth
        step_4 = f"Corrected and verified solution: ${exact_ground_truth}$"

    # 4. Board Interception & Visual Card Construction
    if show_on_board:
        if guided_mode:
            scaffold = step_1 or "Start by identifying the operation that must be done first."
            next_question = student_prompt or "What is the next small step, and why does it come first?"
            card_content = (
                f"### Let's solve it together\n\n"
                f"**Problem**\n\n{problem_statement}\n\n"
                f"---\n\n"
                f"### First step\n\n{scaffold}\n\n"
                f"---\n\n"
                f"### Your turn\n\n{next_question}\n"
            )
        else:
            try:
                final_latex = sympy.latex(_safe_parse(str(final_expr)))
            except Exception:
                final_latex = str(final_expr).strip().strip("$")
            result_heading = "Verified result" if verification_res.is_correct else "Result — verification pending"
            verification_note = "" if verification_res.is_correct else f"\n\n**Verification:** {verification_res.message}\n"
            card_content = (
                f"### 🎯 Step-by-Step Resolution\n\n"
                f"**Problem**\n\n{problem_statement}\n\n"
                f"---\n\n"
                f"### 1. Given & principle\n\n{step_1}\n\n"
                f"---\n\n"
                f"### 2. Formula & setup\n\n{step_2}\n\n"
                f"---\n\n"
                f"### 3. Calculation & derivation\n\n{step_3}\n\n"
                f"---\n\n"
                f"### 4. {result_heading}\n\n{step_4}\n\n"
                f"$$\\mathbf{{{final_latex}}}$$\n{verification_note}"
            )

        board_args = {
            "action": "add",
            "content": card_content,
            "content_type": "text",
            "priority": "high"
        }
        b_res, b_chunks = await board_tool.execute(board_args, db, session_id)
        sse_chunks.extend(b_chunks)

    if session_id:
        try:
            from app.shared.services.cache_service import cache_service
            await cache_service.set(f"session:{session_id}:last_tool", "solve_problem", expire=600)
        except Exception:
            pass

    public_solution_steps = {
        "step_1": step_1,
        "step_2": step_2 if not guided_mode else "",
        "step_3": step_3 if not guided_mode else "",
        "step_4": step_4 if not guided_mode else "",
    }

    return {
        "status": "success",
        "problem": problem_statement,
        "problem_type": prob_type.value,
        "is_verified": verification_res.is_correct if not guided_mode else None,
        "verification_status": verification_res.status.value,
        "verification_method": verification_res.method.value,
        "verification_message": verification_res.message,
        "final_expression": final_expr if not guided_mode else None,
        "solution_steps": public_solution_steps,
        "tutor_speech_nudge": (student_prompt or tutor_speech) if guided_mode else tutor_speech,
        "waiting_for_student": guided_mode,
        "board_updated": show_on_board
    }, sse_chunks
