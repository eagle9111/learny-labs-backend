"""
Deterministic Mathematical & Symbolic Verification Service
Provides exact formal verification for algebraic equations, calculus derivatives,
integrals, and symbolic simplifications using SymPy.
"""

import asyncio
import logging
import re
from typing import Any
from pydantic import BaseModel, Field

import sympy
from sympy.parsing.sympy_parser import (
    parse_expr,
    standard_transformations,
    implicit_multiplication_application,
    convert_xor,
)

from app.common.enums import VerificationStatus, VerificationMethod, ProblemType

logger = logging.getLogger(__name__)

TRANSFORMATIONS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)


class VerificationResult(BaseModel):
    status: VerificationStatus
    method: VerificationMethod
    is_correct: bool
    ground_truth: str | None = None
    evaluated_diff: float | None = None
    message: str = ""
    details: dict[str, Any] = Field(default_factory=dict)


def _safe_parse(expr_str: str) -> sympy.Expr:
    """Sanitize and parse a mathematical string into a SymPy expression."""
    clean_str = expr_str.strip()
    # Normalize common notation
    clean_str = clean_str.replace("×", "*").replace("÷", "/")
    # Remove leading LaTeX formatting wrappers if present
    clean_str = re.sub(r'^\$+|\$+$', '', clean_str).strip()
    clean_str = re.sub(r'\\left|\\right', '', clean_str)
    clean_str = clean_str.replace('\\cdot', '*').replace('\\times', '*')
    clean_str = clean_str.replace('^', '**')
    if len(clean_str) > 2048 or re.search(r'[^a-zA-Z0-9_+*/().,\s-]|__|\.\s*[a-zA-Z_]', clean_str):
        raise ValueError('Unsupported mathematical expression syntax')
    # parse_expr evaluates transformed Python. Expose only mathematical constructors,
    # never its default Python builtins or the full SymPy module namespace.
    math_names = ('sin', 'cos', 'tan', 'cot', 'sec', 'csc', 'asin', 'acos', 'atan',
                  'sinh', 'cosh', 'tanh', 'log', 'exp', 'sqrt', 'Abs', 'floor',
                  'ceiling', 'factorial', 'gamma', 'erf', 'pi', 'E', 'oo', 'I')
    safe_globals = {name: getattr(sympy, name) for name in math_names}
    safe_globals.update({'__builtins__': {}, 'Symbol': sympy.Symbol, 'Function': sympy.Function,
                         'Integer': sympy.Integer, 'Float': sympy.Float, 'Rational': sympy.Rational})
    return parse_expr(clean_str, transformations=TRANSFORMATIONS, global_dict=safe_globals)


class MathVerificationService:
    """Formal deterministic math and logic verification service."""

    @staticmethod
    def _verify_equation_sync(
        equation_str: str,
        variable: str,
        candidate_val_str: str | float
    ) -> VerificationResult:
        try:
            # Handle equation split: '=' or '=='
            if "=" in equation_str:
                parts = equation_str.split("=")
                lhs_str = parts[0]
                rhs_str = "=".join(parts[1:])  # in case of accidental multiple =
            else:
                lhs_str = equation_str
                rhs_str = "0"

            lhs_expr = _safe_parse(lhs_str)
            rhs_expr = _safe_parse(rhs_str)
            var_sym = sympy.Symbol(variable.strip())
            cand_expr = _safe_parse(str(candidate_val_str))

            diff_expr = sympy.simplify(lhs_expr - rhs_expr)
            substituted = sympy.simplify(diff_expr.subs(var_sym, cand_expr))

            # Symbolic exact zero
            if substituted == 0 or substituted == sympy.S.Zero:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    method=VerificationMethod.EQUATION_ROOT_CHECK,
                    is_correct=True,
                    message=f"Root {variable} = {cand_expr} exactly satisfies {equation_str}",
                    details={"substituted_residual": 0}
                )

            # Numerical residual test (handles floats like 3.14159)
            try:
                numeric_val = float(sympy.N(substituted))
                if abs(numeric_val) < 1e-6:
                    return VerificationResult(
                        status=VerificationStatus.VERIFIED,
                        method=VerificationMethod.NUMERICAL_EVALUATION,
                        is_correct=True,
                        evaluated_diff=numeric_val,
                        message=f"Root {variable} = {cand_expr} satisfies {equation_str} within numerical tolerance",
                        details={"residual": numeric_val}
                    )
                return VerificationResult(
                    status=VerificationStatus.REFUTED,
                    method=VerificationMethod.EQUATION_ROOT_CHECK,
                    is_correct=False,
                    evaluated_diff=numeric_val,
                    message=f"Root {variable} = {cand_expr} fails with non-zero residual {numeric_val}",
                    details={"residual": numeric_val}
                )
            except (TypeError, ValueError):
                return VerificationResult(
                    status=VerificationStatus.REFUTED,
                    method=VerificationMethod.EQUATION_ROOT_CHECK,
                    is_correct=False,
                    message=f"Root {variable} = {cand_expr} does not reduce to zero: {substituted}",
                    details={"symbolic_residual": str(substituted)}
                )

        except Exception as e:
            return VerificationResult(
                status=VerificationStatus.SYNTAX_ERROR,
                method=VerificationMethod.EQUATION_ROOT_CHECK,
                is_correct=False,
                message=f"Failed to parse equation or candidate value: {e}",
                details={"error": str(e)}
            )

    @staticmethod
    def _verify_equivalence_sync(expr_a: str, expr_b: str) -> VerificationResult:
        try:
            a = _safe_parse(expr_a)
            b = _safe_parse(expr_b)

            diff = sympy.simplify(a - b)
            if diff == 0 or diff == sympy.S.Zero:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    method=VerificationMethod.SYMBOLIC_EQUIVALENCE,
                    is_correct=True,
                    ground_truth=str(a),
                    message=f"Expression {expr_b} is symbolically equivalent to {expr_a}",
                    details={"simplified_diff": 0}
                )

            # Try trigonometric / exponential expansion if standard simplify didn't zero
            expanded_diff = sympy.simplify(sympy.trigsimp(diff))
            if expanded_diff == 0:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    method=VerificationMethod.SYMBOLIC_EQUIVALENCE,
                    is_correct=True,
                    ground_truth=str(a),
                    message=f"Expression {expr_b} is symbolically equivalent under trigonometric reduction",
                    details={"simplified_diff": 0}
                )

            return VerificationResult(
                status=VerificationStatus.REFUTED,
                method=VerificationMethod.SYMBOLIC_EQUIVALENCE,
                is_correct=False,
                ground_truth=str(a),
                message=f"Expressions are not equivalent. Difference: {diff}",
                details={"difference": str(diff)}
            )
        except Exception as e:
            return VerificationResult(
                status=VerificationStatus.SYNTAX_ERROR,
                method=VerificationMethod.SYMBOLIC_EQUIVALENCE,
                is_correct=False,
                message=f"Syntax parsing error: {e}",
                details={"error": str(e)}
            )

    @staticmethod
    def _verify_derivative_sync(
        function_str: str,
        variable: str,
        proposed_derivative_str: str
    ) -> VerificationResult:
        try:
            f = _safe_parse(function_str)
            var_sym = sympy.Symbol(variable.strip())
            prop = _safe_parse(proposed_derivative_str)

            actual_derivative = sympy.diff(f, var_sym)
            diff = sympy.simplify(actual_derivative - prop)

            if diff == 0:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    method=VerificationMethod.DERIVATIVE_CHECK,
                    is_correct=True,
                    ground_truth=str(actual_derivative),
                    message=f"Derivative d/d{variable} of {function_str} is verified: {prop}",
                    details={"computed_derivative": str(actual_derivative)}
                )
            return VerificationResult(
                status=VerificationStatus.REFUTED,
                method=VerificationMethod.DERIVATIVE_CHECK,
                is_correct=False,
                ground_truth=str(actual_derivative),
                message=f"Derivative mismatch! Computed: {actual_derivative}, Proposed: {prop}",
                details={"computed_derivative": str(actual_derivative), "difference": str(diff)}
            )
        except Exception as e:
            return VerificationResult(
                status=VerificationStatus.SYNTAX_ERROR,
                method=VerificationMethod.DERIVATIVE_CHECK,
                is_correct=False,
                message=f"Derivative parsing error: {e}",
                details={"error": str(e)}
            )

    @staticmethod
    def _verify_integral_sync(
        integrand_str: str,
        variable: str,
        proposed_antiderivative_str: str
    ) -> VerificationResult:
        try:
            integrand = _safe_parse(integrand_str)
            var_sym = sympy.Symbol(variable.strip())
            proposed_anti = _safe_parse(proposed_antiderivative_str)

            # Fundamental Theorem of Calculus: d/dx [Antiderivative] == Integrand
            derivative_of_anti = sympy.diff(proposed_anti, var_sym)
            diff = sympy.simplify(derivative_of_anti - integrand)

            if diff == 0:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    method=VerificationMethod.INTEGRAL_CHECK,
                    is_correct=True,
                    ground_truth=str(proposed_anti),
                    message=f"Antiderivative verified via FTC differentiation: d/d{variable}[{proposed_antiderivative_str}] == {integrand_str}",
                    details={"differentiated_check": str(derivative_of_anti)}
                )
            return VerificationResult(
                status=VerificationStatus.REFUTED,
                method=VerificationMethod.INTEGRAL_CHECK,
                is_correct=False,
                message=f"Antiderivative check failed. d/d{variable}[{proposed_antiderivative_str}] = {derivative_of_anti} != {integrand_str}",
                details={"differentiated": str(derivative_of_anti), "difference": str(diff)}
            )
        except Exception as e:
            return VerificationResult(
                status=VerificationStatus.SYNTAX_ERROR,
                method=VerificationMethod.INTEGRAL_CHECK,
                is_correct=False,
                message=f"Integral verification syntax error: {e}",
                details={"error": str(e)}
            )

    @staticmethod
    def _verify_numerical_sync(
        expected: str | float | int,
        candidate: str | float | int,
        tolerance: float = 1e-4
    ) -> VerificationResult:
        try:
            e_val = float(sympy.N(_safe_parse(str(expected))))
            c_val = float(sympy.N(_safe_parse(str(candidate))))
            diff = abs(e_val - c_val)

            if diff <= tolerance:
                return VerificationResult(
                    status=VerificationStatus.VERIFIED,
                    method=VerificationMethod.NUMERICAL_EVALUATION,
                    is_correct=True,
                    ground_truth=str(e_val),
                    evaluated_diff=diff,
                    message=f"Candidate value {c_val} matches expected {e_val} within tolerance {tolerance}",
                    details={"expected": e_val, "candidate": c_val, "diff": diff}
                )
            return VerificationResult(
                status=VerificationStatus.REFUTED,
                method=VerificationMethod.NUMERICAL_EVALUATION,
                is_correct=False,
                ground_truth=str(e_val),
                evaluated_diff=diff,
                message=f"Numerical mismatch: expected {e_val}, got {c_val} (diff: {diff})",
                details={"expected": e_val, "candidate": c_val, "diff": diff}
            )
        except Exception as e:
            return VerificationResult(
                status=VerificationStatus.SYNTAX_ERROR,
                method=VerificationMethod.NUMERICAL_EVALUATION,
                is_correct=False,
                message=f"Numerical evaluation parsing error: {e}",
                details={"error": str(e)}
            )

    # Async wrappers with timeout protection (max 3 seconds per verification)
    async def verify_equation(
        self,
        equation_str: str,
        variable: str,
        candidate_val_str: str | float,
        timeout: float = 3.0
    ) -> VerificationResult:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._verify_equation_sync, equation_str, variable, candidate_val_str),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            return VerificationResult(
                status=VerificationStatus.INDETERMINATE,
                method=VerificationMethod.EQUATION_ROOT_CHECK,
                is_correct=False,
                message="Verification computation timed out."
            )

    async def verify_equivalence(
        self,
        expr_a: str,
        expr_b: str,
        timeout: float = 3.0
    ) -> VerificationResult:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._verify_equivalence_sync, expr_a, expr_b),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            return VerificationResult(
                status=VerificationStatus.INDETERMINATE,
                method=VerificationMethod.SYMBOLIC_EQUIVALENCE,
                is_correct=False,
                message="Equivalence simplification timed out."
            )

    async def verify_derivative(
        self,
        function_str: str,
        variable: str,
        proposed_derivative_str: str,
        timeout: float = 3.0
    ) -> VerificationResult:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._verify_derivative_sync, function_str, variable, proposed_derivative_str),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            return VerificationResult(
                status=VerificationStatus.INDETERMINATE,
                method=VerificationMethod.DERIVATIVE_CHECK,
                is_correct=False,
                message="Derivative verification timed out."
            )

    async def verify_integral(
        self,
        integrand_str: str,
        variable: str,
        proposed_antiderivative_str: str,
        timeout: float = 3.0
    ) -> VerificationResult:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._verify_integral_sync, integrand_str, variable, proposed_antiderivative_str),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            return VerificationResult(
                status=VerificationStatus.INDETERMINATE,
                method=VerificationMethod.INTEGRAL_CHECK,
                is_correct=False,
                message="Integral verification timed out."
            )

    async def verify_numerical(
        self,
        expected: str | float | int,
        candidate: str | float | int,
        tolerance: float = 1e-4,
        timeout: float = 3.0
    ) -> VerificationResult:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self._verify_numerical_sync, expected, candidate, tolerance),
                timeout=timeout
            )
        except asyncio.TimeoutError:
            return VerificationResult(
                status=VerificationStatus.INDETERMINATE,
                method=VerificationMethod.NUMERICAL_EVALUATION,
                is_correct=False,
                message="Numerical evaluation timed out."
            )


# Global singleton instance
math_verifier_service = MathVerificationService()
