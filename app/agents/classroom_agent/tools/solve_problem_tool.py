from google.genai import types


def get_solve_problem_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="solve_problem",
        description=(
            "Formally solves and mathematically verifies calculations, equations, derivatives, integrals, and scientific computations step-by-step using deterministic symbolic algebra. "
            "Use ONLY for mathematical, numerical, or symbolic computations; NOT for general non-math explanations or essays. "
            "Default to solution_mode='guided' for worksheets and tutoring: post only a first-step scaffold and a question, hiding later steps and the answer. "
            "Use solution_mode='full' only when the student explicitly requests a complete worked solution or final answer."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "problem_statement": types.Schema(
                    type=types.Type.STRING,
                    description="The exact text, equation, or exercise prompt to solve."
                ),
                "problem_type": types.Schema(
                    type=types.Type.STRING,
                    description="Optional problem category: 'algebraic_equation', 'calculus_derivative', 'calculus_integral', 'numerical_arithmetic', 'simplification', 'word_problem', 'general'."
                ),
                "variable": types.Schema(
                    type=types.Type.STRING,
                    description="Optional target variable being solved for or differentiated (e.g. 'x', 't')."
                ),
                "show_on_board": types.Schema(
                    type=types.Type.BOOLEAN,
                    description="Whether to automatically post the 4-step verified resolution card onto the blackboard (default: true)."
                ),
                "solution_mode": types.Schema(
                    type=types.Type.STRING,
                    enum=["guided", "full"],
                    description="Use guided unless the student explicitly asks for the full solution or final answer. Guided mode hides the answer and asks the student to do the next step."
                ),
                "faded_step": types.Schema(
                    type=types.Type.INTEGER,
                    description="Optional step index for faded scaffolding (e.g., 1 to provide only the first step and let student finish)."
                )
            },
            required=["problem_statement"]
        )
    )
