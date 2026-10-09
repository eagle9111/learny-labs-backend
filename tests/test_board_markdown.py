from app.agents.classroom_agent.services.board_markdown import normalize_board_markdown
from app.agents.classroom_agent.services.board_content_normalizer import normalize_board_content
from app.shared.services.math_problem_detector import detect_math_problem
from app.common.enums import ProblemType


def test_valid_display_math_is_preserved_and_normalization_is_idempotent():
    text = "Given:\n\n$$\n" + r"A = \frac{7}{4} - \frac{\frac{3}{4}}{(\frac{1}{2}-2)^2}" + "\n$$\n\nNext step."
    normalized = normalize_board_markdown(text)
    assert normalize_board_markdown(normalized) == normalized
    assert normalized.count("$$") == 2
    assert r"\frac{\frac{3}{4}}" in normalized
    assert normalize_board_content("text", text)[1] == normalized


def test_typed_math_blocks_preserve_nested_fractions_without_llm_delimiters():
    normalized = normalize_board_markdown([
        {"type": "text", "content": "Simplify the complex fraction:"},
        {"type": "math", "latex": r"\frac{\frac{3}{4}}{\frac{9}{4}} = \frac{1}{3}"},
    ])
    assert normalized.startswith("Simplify the complex fraction:\n\n$$\n")
    assert normalized.endswith("\n$$")
    assert r"\frac{1}{3}" in normalized


def test_board_math_fences_survive_the_general_board_normalizer():
    source = "```math\n" + r"\frac{17}{12}" + "\n```"
    kind, normalized = normalize_board_content("text", source)
    assert kind == "text"
    assert normalized == "$$\n" + r"\frac{17}{12}" + "\n$$"


def test_programming_fences_are_preserved():
    source = '```js\nconst price = "$5";\n```'
    assert normalize_board_content("text", source) == ("text", source)


def test_named_simplification_is_not_classified_as_an_equation():
    detected = detect_math_problem("Simplify A = 7/4 - (3/4) / ((1/2 - 2)^2) into an irreducible fraction.")
    assert detected.problem_type == ProblemType.SIMPLIFICATION
    assert detected.problem_statement == "7/4 - (3/4) / ((1/2 - 2)^2)"
