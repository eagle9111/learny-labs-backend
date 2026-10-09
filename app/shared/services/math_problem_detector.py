"""
Deterministic Math Problem Detection Service.
Identifies whether student input contains an explicit mathematical problem
requiring formal derivation, symbolic computation, or equation solving.
Used to enforce pre-verification through solve_problem before the tutor speaks.
"""

import re
from typing import NamedTuple
from app.common.enums import ProblemType


class DetectedMathProblem(NamedTuple):
    is_math: bool
    problem_statement: str
    variable: str
    problem_type: ProblemType


# Purely conceptual queries (definitions, high-level intuition, non-computational) and non-math idioms
_CONCEPTUAL_PATTERNS = [
    r"^(?:what|how|why)\s+(?:is|are)\s+(?:a|an)\s+(?:derivative|integral|equation|function|calculus|algebra|limit)\s*\??$",
    r"^(?:what\s+does\s+(?:derivative|integral|calculus)\s+mean)\b",
    r"^(?:what\s+is\s+(?:the\s+)?definition\s+of\s+(?:a\s+|an\s+|the\s+)?(?:derivative|integral|equation|calculus))\b",
    r"^(?:explain|describe)\s+(?:what\s+(?:a|an)\s+|the\s+concept\s+of\s+)(?:derivative|integral|equation|calculus|slope)\b",
    r"^(?:why\s+do\s+we\s+need|why\s+is\s+math\s+important)\b",
    r"^(?:hi|hello|hey|good\s+morning|good\s+evening|help|thanks|thank\s+you)\b",
    r"^(?:i\s+don'?t\s+get\s+it|i\s+don'?t\s+understand|can\s+you\s+help\s+me)\b",
    r"\bsolve\s+(?:a\s+|the\s+)?(?:conflict|dispute|crisis|mystery|crime|argument|issue|problem\s+with)\b",
    r"\bintegral\s+(?:to|part|role|element|component|aspect)\b",
    r"\bproof\s+of\s+concept\b",
    r"\b(?:living|social|fool|bullet)\s+proof\b",
    r"\bburden\s+of\s+proof\b",
    r"\bderive\s+(?:pleasure|satisfaction|meaning|benefit|comfort)\b",
]

_CONCEPTUAL_REGEX = [re.compile(p, re.IGNORECASE) for p in _CONCEPTUAL_PATTERNS]


def extract_simplification_expression(text: str) -> str:
    expression = re.sub(r'^(?:please\s+)?(?:simplify|factor|expand)\s+', '', text.strip(), flags=re.I)
    expression = re.sub(r'\s+(?:into|as|to)\s+(?:an?\s+|the\s+)?(?:irreducible|reduced|simplest|fraction|lowest|expanded|factored)\b.*$', '', expression, flags=re.I)
    expression = re.sub(r'^[A-Za-z]\w*\s*=\s*', '', expression)
    return expression.rstrip('. ?').strip()


def _extract_variable(expr: str, full_text: str) -> str:
    """Extracts target variable from expression or explicit prompt cues."""
    # Explicit "solve for x" or "w.r.t. t"
    explicit = re.search(r'(?:solve\s+for|with\s+respect\s+to|w\.r\.t\.?|variable)\s+([a-zA-Z])\b', full_text, re.IGNORECASE)
    if explicit:
        return explicit.group(1).lower()

    # Strip function names
    cleaned = re.sub(r'\b(?:sin|cos|tan|cot|sec|csc|log|ln|exp|sqrt|diff|int)\b', '', expr, flags=re.IGNORECASE)
    
    # Pick first algebraic variable character appearing in expression
    for ch in cleaned:
        c = ch.lower()
        if c in ('x', 'y', 'z', 't', 'u', 'v', 'w', 's', 'n', 'k'):
            return c

    return "x"


def detect_math_problem(text: str) -> DetectedMathProblem:
    """
    Analyzes input text to determine if it is an actionable mathematical problem.
    Returns DetectedMathProblem with is_math=True and extracted problem details if matched.
    """
    clean = text.strip()
    if not clean or len(clean) < 2:
        return DetectedMathProblem(False, "", "x", ProblemType.GENERAL)

    # 1. Reject purely conceptual questions and conversational greetings
    for creg in _CONCEPTUAL_REGEX:
        if creg.search(clean):
            return DetectedMathProblem(False, "", "x", ProblemType.GENERAL)

    # 2. Calculus: Derivative
    # e.g., "find derivative of 3x^2", "derivative of sin(x)", "d/dx(sin(x))", "differentiate x*ln(x)"
    deriv_match = re.search(
        r'(?:(?:find\s+(?:the\s+)?|what\s+is\s+(?:the\s+)?)?\bderivative\b\s+(?:of\s+)?|d/d[a-z]\s*\(?|differentiate\s+(?:the\s+function\s+)?)([^?.\n]+)',
        clean,
        re.IGNORECASE
    )
    if deriv_match:
        raw_expr = deriv_match.group(1).strip().rstrip(')').strip()
        var = _extract_variable(raw_expr, clean)
        if len(raw_expr) >= 2 and any(c in raw_expr for c in ['x', 'y', 'z', 't', '^', '*', '+', '-', '/', 'sin', 'cos', 'tan', 'ln', 'exp', 'log']):
            return DetectedMathProblem(True, f"derivative of {raw_expr}", var, ProblemType.CALCULUS_DERIVATIVE)

    # 3. Calculus: Integral
    # e.g., "integral of 3x^2 dx", "integrate cos(x)", "find antiderivative of 1/x"
    integ_match = re.search(
        r'(?:(?:find\s+(?:the\s+)?|what\s+is\s+(?:the\s+)?)?integral\s+of\s+|integrate\s+|antiderivative\s+(?:of\s+)?)([^?.\n]+)',
        clean,
        re.IGNORECASE
    )
    if integ_match:
        raw_expr = integ_match.group(1).strip()
        raw_expr = re.sub(r'\s*d[a-z]\s*$', '', raw_expr, flags=re.IGNORECASE).strip()
        var = _extract_variable(raw_expr, clean)
        if len(raw_expr) >= 1 and any(c in raw_expr for c in ['x', 'y', 'z', 't', '^', '*', '+', '-', '/', 'sin', 'cos', 'tan', 'ln', 'exp', 'log', '0', '1', '2', '3', '4', '5', '6', '7', '8', '9']):
            return DetectedMathProblem(True, f"integral of {raw_expr}", var, ProblemType.CALCULUS_INTEGRAL)

    # A named expression ("simplify A = ...") is a simplification, not an equation to solve.
    if re.match(r'^(?:please\s+)?(?:simplify|factor|expand)\s+', clean, re.I):
        expr = extract_simplification_expression(clean)
        if len(expr) >= 2:
            return DetectedMathProblem(True, expr, _extract_variable(expr, clean), ProblemType.SIMPLIFICATION)

    # 4. Algebraic Equations with equality '=' (including absolute value |...|)
    # e.g. "solve x^2 - 5x + 6 = 0", "2x + 7 = 15", "y^2 = 16", "|2x - 4| = 6"
    if "=" in clean and not ("==" in clean):
        eq_search = re.search(r'(?:(?:solve|find\s+(?:roots?\s+for|solution\s+for|x|y|z|t)?)\s*:?\s*)?([a-zA-Z0-9\s()^/*+\-\.\\|]+=[a-zA-Z0-9\s()^/*+\-\.\\|]+)', clean, re.IGNORECASE)
        if eq_search:
            eq_str = eq_search.group(1).strip()
            has_var = bool(re.search(r'[a-zA-Z]', eq_str))
            has_math = bool(re.search(r'[\d^/*+\-\\|]', eq_str))
            if has_var and has_math and len(eq_str) >= 3:
                var = _extract_variable(eq_str, clean)
                return DetectedMathProblem(True, eq_str, var, ProblemType.ALGEBRAIC_EQUATION)

    # 5. Geometry & Physics Calculations with numbers
    # e.g. "find the hypotenuse of a right triangle with legs 6 and 8"
    geom_match = re.search(r'(?:find|calculate|what\s+is|evaluate)?\s*(?:the\s+)?(?:hypotenuse|area|perimeter|volume|kinetic\s+energy|potential\s+energy|force|momentum)\b.*?\d+', clean, re.IGNORECASE)
    if geom_match:
        var = _extract_variable(clean, clean)
        return DetectedMathProblem(True, clean, var, ProblemType.GENERAL)

    # 6. Simplification, Factoring, Expansion
    # e.g. "simplify (x^2 - 4)/(x - 2)", "factor x^2 - 9", "expand (x + 3)^2"
    simp_match = re.search(r'^(?:please\s+)?(?:simplify|factor|expand)\s+([^?.\n]+)', clean, re.IGNORECASE)
    if simp_match:
        expr = simp_match.group(1).strip()
        var = _extract_variable(expr, clean)
        if len(expr) >= 2:
            return DetectedMathProblem(True, expr, var, ProblemType.SIMPLIFICATION)

    # 7. Explicit "solve" or "evaluate" with arithmetic/algebraic expression or functions
    eval_match = re.search(r'^(?:solve|calculate|evaluate|what\s+is)\s+([0-9a-zA-Z\s()^/*+\-\.\|]{3,})', clean, re.IGNORECASE)
    if eval_match:
        expr = eval_match.group(1).strip()
        has_ops = bool(re.search(r'[\^/*+\-\|]|(?:log|ln|sqrt|sin|cos|tan)\b', expr, re.IGNORECASE))
        if has_ops:
            var = _extract_variable(expr, clean)
            return DetectedMathProblem(True, expr, var, ProblemType.GENERAL)

    return DetectedMathProblem(False, "", "x", ProblemType.GENERAL)
