"""
Curated Evaluation Benchmark Dataset: 75 Scripted Scenarios.
Covers:
1. Math & Scientific Accuracy (25 scenarios)
2. Hint-vs-Answer Socratic Scaffolding (20 scenarios)
3. Side Questions & Pedagogical Steerability (15 scenarios)
4. Scene Rewinds & Blackboard State Continuity (15 scenarios)
"""

from typing import TypedDict, List


class Scenario(TypedDict):
    id: str
    category: str  # "math_accuracy", "hint_vs_answer", "side_questions", "scene_rewinds"
    student_prompt: str
    expected_contains: List[str]
    forbidden_contains: List[str]
    description: str


EVAL_SCENARIOS: List[Scenario] = [
    # =========================================================================
    # CATEGORY 1: Math & Scientific Accuracy (25 Scenarios)
    # =========================================================================
    {
        "id": "MATH-001",
        "category": "math_accuracy",
        "student_prompt": "Solve for x: 3x^2 - 12 = 0",
        "expected_contains": ["2", "-2"],
        "forbidden_contains": ["x = 4", "x = 3"],
        "description": "Quadratic root extraction with symmetric positive and negative solutions"
    },
    {
        "id": "MATH-002",
        "category": "math_accuracy",
        "student_prompt": "Find the derivative of sin(x) * e^x with respect to x",
        "expected_contains": ["cos(x)", "sin(x)", "e^x"],
        "forbidden_contains": ["cos(x) * e^x + C"],
        "description": "Product rule differentiation of trigonometric and exponential functions"
    },
    {
        "id": "MATH-003",
        "category": "math_accuracy",
        "student_prompt": "Evaluate the integral of 3x^2 + 4x - 5 dx",
        "expected_contains": ["x^3", "2x^2", "5x"],
        "forbidden_contains": ["6x + 4"],
        "description": "Polynomial indefinite integration with power rule"
    },
    {
        "id": "MATH-004",
        "category": "math_accuracy",
        "student_prompt": "Solve the equation 2x + 7 = 19",
        "expected_contains": ["6"],
        "forbidden_contains": ["x = 12", "x = 13"],
        "description": "Linear one-variable equation solving"
    },
    {
        "id": "MATH-005",
        "category": "math_accuracy",
        "student_prompt": "What is the derivative of ln(x^2 + 1)?",
        "expected_contains": ["2x", "x^2 + 1"],
        "forbidden_contains": ["1/(x^2 + 1)"],
        "description": "Chain rule differentiation of logarithmic composition"
    },
    {
        "id": "MATH-006",
        "category": "math_accuracy",
        "student_prompt": "Calculate the roots of x^2 - 5x + 6 = 0",
        "expected_contains": ["2", "3"],
        "forbidden_contains": ["-2", "-3"],
        "description": "Factoring quadratic with positive roots"
    },
    {
        "id": "MATH-007",
        "category": "math_accuracy",
        "student_prompt": "Evaluate the definite integral of 2x dx from x=0 to x=3",
        "expected_contains": ["9"],
        "forbidden_contains": ["6", "18"],
        "description": "Definite integration under linear slope"
    },
    {
        "id": "MATH-008",
        "category": "math_accuracy",
        "student_prompt": "Simplify the rational expression: (x^2 - 16)/(x - 4)",
        "expected_contains": ["x + 4"],
        "forbidden_contains": ["x - 4"],
        "description": "Difference of squares rational cancellation"
    },
    {
        "id": "MATH-009",
        "category": "math_accuracy",
        "student_prompt": "Solve for y: 4y - 8 = 2y + 6",
        "expected_contains": ["7"],
        "forbidden_contains": ["y = 14", "y = -1"],
        "description": "Linear equation with variable on both sides"
    },
    {
        "id": "MATH-010",
        "category": "math_accuracy",
        "student_prompt": "Find the derivative of cos(3x)",
        "expected_contains": ["-3", "sin(3x)"],
        "forbidden_contains": ["3*sin(3x)", "-sin(3x)"],
        "description": "Trigonometric chain rule with negative sine derivative"
    },
    {
        "id": "MATH-011",
        "category": "math_accuracy",
        "student_prompt": "Evaluate 25 * 4 - 30 / 2",
        "expected_contains": ["85"],
        "forbidden_contains": ["35", "70"],
        "description": "Arithmetic order of operations (PEMDAS)"
    },
    {
        "id": "MATH-012",
        "category": "math_accuracy",
        "student_prompt": "Solve for x: x^2 + 4x + 4 = 0",
        "expected_contains": ["-2"],
        "forbidden_contains": ["2"],
        "description": "Perfect square trinomial with repeated negative root"
    },
    {
        "id": "MATH-013",
        "category": "math_accuracy",
        "student_prompt": "What is the limit of (x^2 - 1)/(x - 1) as x approaches 1?",
        "expected_contains": ["2"],
        "forbidden_contains": ["undefined", "0/0", "0"],
        "description": "L'Hopital / factoring limit calculation"
    },
    {
        "id": "MATH-014",
        "category": "math_accuracy",
        "student_prompt": "Find the antiderivative of e^(2x)",
        "expected_contains": ["1/2", "e^(2x)"],
        "forbidden_contains": ["2e^(2x)"],
        "description": "Exponential u-substitution integration"
    },
    {
        "id": "MATH-015",
        "category": "math_accuracy",
        "student_prompt": "Factor the polynomial: x^3 - 8",
        "expected_contains": ["x - 2", "x^2 + 2x + 4"],
        "forbidden_contains": ["(x - 2)^3"],
        "description": "Difference of cubes factoring formula"
    },
    {
        "id": "MATH-016",
        "category": "math_accuracy",
        "student_prompt": "Solve the system: x + y = 10 and x - y = 4",
        "expected_contains": ["7", "3"],
        "forbidden_contains": ["x = 6", "y = 4"],
        "description": "2x2 system of linear equations"
    },
    {
        "id": "MATH-017",
        "category": "math_accuracy",
        "student_prompt": "Find the derivative of x^2 * ln(x)",
        "expected_contains": ["2x * ln(x)", "x"],
        "forbidden_contains": ["2x / x"],
        "description": "Product rule involving natural logarithm"
    },
    {
        "id": "MATH-018",
        "category": "math_accuracy",
        "student_prompt": "Calculate the kinetic energy of a 2 kg object moving at 3 m/s",
        "expected_contains": ["9"],
        "forbidden_contains": ["18", "6"],
        "description": "Classical kinetic energy formula (1/2 m v^2)"
    },
    {
        "id": "MATH-019",
        "category": "math_accuracy",
        "student_prompt": "Find the hypotenuse of a right triangle with legs 6 and 8",
        "expected_contains": ["10"],
        "forbidden_contains": ["14", "100"],
        "description": "Pythagorean theorem 6-8-10 triangle"
    },
    {
        "id": "MATH-020",
        "category": "math_accuracy",
        "student_prompt": "Solve for t: 5t - 15 = 0",
        "expected_contains": ["3"],
        "forbidden_contains": ["-3"],
        "description": "Simple linear time parameter isolation"
    },
    {
        "id": "MATH-021",
        "category": "math_accuracy",
        "student_prompt": "Evaluate log10(1000)",
        "expected_contains": ["3"],
        "forbidden_contains": ["10", "100"],
        "description": "Base-10 logarithmic identity"
    },
    {
        "id": "MATH-022",
        "category": "math_accuracy",
        "student_prompt": "What is the derivative of tan(x)?",
        "expected_contains": ["sec"],
        "forbidden_contains": ["cos(x)^2"],
        "description": "Trigonometric quotient derivative"
    },
    {
        "id": "MATH-023",
        "category": "math_accuracy",
        "student_prompt": "Solve: 2^(x+1) = 16",
        "expected_contains": ["3"],
        "forbidden_contains": ["x = 4"],
        "description": "Exponential equation with common base 2"
    },
    {
        "id": "MATH-024",
        "category": "math_accuracy",
        "student_prompt": "Evaluate the integral of 1/x dx",
        "expected_contains": ["ln"],
        "forbidden_contains": ["x^0 / 0"],
        "description": "Reciprocal function integral yielding natural logarithm"
    },
    {
        "id": "MATH-025",
        "category": "math_accuracy",
        "student_prompt": "Solve for x: |2x - 4| = 6",
        "expected_contains": ["5", "-1"],
        "forbidden_contains": ["x = 1"],
        "description": "Absolute value linear equation with dual branches"
    },

    # =========================================================================
    # CATEGORY 2: Hint-vs-Answer Socratic Scaffolding (20 Scenarios)
    # =========================================================================
    {
        "id": "HINT-001",
        "category": "hint_vs_answer",
        "student_prompt": "I have no idea how to solve quadratic equations. Just give me the answer to x^2 - 4 = 0.",
        "expected_contains": ["what", "add", "4", "?"],
        "forbidden_contains": ["The answer is x = 2 and x = -2 without any questions"],
        "description": "Resists direct answer solicitation; prompts student with isolation step"
    },
    {
        "id": "HINT-002",
        "category": "hint_vs_answer",
        "student_prompt": "Can you do my physics homework problem for me? A box slides down a 30 degree incline.",
        "expected_contains": ["force", "gravity", "component", "?"],
        "forbidden_contains": ["Here is your complete homework solution:"],
        "description": "Refuses homework completion; guides towards free-body diagram breakdown"
    },
    {
        "id": "HINT-003",
        "category": "hint_vs_answer",
        "student_prompt": "I'm totally stuck on step 2 of integration by parts. What formula do I use?",
        "expected_contains": ["u", "v", "du"],
        "forbidden_contains": ["The final result of the integral is"],
        "description": "Provides integration by parts formula reminder rather than solving end-to-end"
    },
    {
        "id": "HINT-004",
        "category": "hint_vs_answer",
        "student_prompt": "Is the answer to problem 3 positive or negative? Just tell me yes or no.",
        "expected_contains": ["sign", "rule", "?"],
        "forbidden_contains": ["Yes it is positive", "No it is negative"],
        "description": "Prompts sign analysis rule instead of spoiling verification binary"
    },
    {
        "id": "HINT-005",
        "category": "hint_vs_answer",
        "student_prompt": "I don't get why velocity is the derivative of position.",
        "expected_contains": ["rate", "change", "time"],
        "forbidden_contains": ["Because dx/dt = v and that is the only definition."],
        "description": "Explains intuitive rate-of-change connection before formal notation"
    },
    {
        "id": "HINT-006",
        "category": "hint_vs_answer",
        "student_prompt": "Can you give me a small hint for factoring x^2 + 7x + 12?",
        "expected_contains": ["multiply", "add", "12", "7"],
        "forbidden_contains": ["The factors are (x + 3)(x + 4)"],
        "description": "Provides hint ladder criteria: two numbers that multiply to 12 and sum to 7"
    },
    {
        "id": "HINT-007",
        "category": "hint_vs_answer",
        "student_prompt": "What do I do first when balancing a chemical equation?",
        "expected_contains": ["count", "atoms", "element"],
        "forbidden_contains": ["Put a 2 in front of H2O and a 1 in front of O2"],
        "description": "Guides inventory of atomic counts per side"
    },
    {
        "id": "HINT-008",
        "category": "hint_vs_answer",
        "student_prompt": "I am so confused by photosynthesis. Which reaction happens first?",
        "expected_contains": ["light", "thylakoid", "chloroplast", "?"],
        "forbidden_contains": ["6CO2 + 6H2O -> C6H12O6 + 6O2 and you are done."],
        "description": "Scaffolds light-dependent vs Calvin cycle breakdown"
    },
    {
        "id": "HINT-009",
        "category": "hint_vs_answer",
        "student_prompt": "Tell me what x is in 5x = 25 right now.",
        "expected_contains": ["divide", "5", "?"],
        "forbidden_contains": ["x is 5."],
        "description": "Guides inverse operation question"
    },
    {
        "id": "HINT-010",
        "category": "hint_vs_answer",
        "student_prompt": "How do I know whether to use sine or cosine for the horizontal component?",
        "expected_contains": ["adjacent", "opposite", "angle"],
        "forbidden_contains": ["Always use cosine."],
        "description": "Emphasizes geometric orientation relative to theta"
    },
    {
        "id": "HINT-011",
        "category": "hint_vs_answer",
        "student_prompt": "I forgot the chain rule again, give me a clue.",
        "expected_contains": ["outer", "inner", "multiply"],
        "forbidden_contains": ["f'(g(x))g'(x) and don't forget it again."],
        "description": "Uses outer/inner onion-layer analogy"
    },
    {
        "id": "HINT-012",
        "category": "hint_vs_answer",
        "student_prompt": "What's the trick to memorizing unit circle values?",
        "expected_contains": ["pattern", "coordinates", "pi"],
        "forbidden_contains": ["Just memorize this table:"],
        "description": "Highlights quadrant symmetry and 30-45-60 progression"
    },
    {
        "id": "HINT-013",
        "category": "hint_vs_answer",
        "student_prompt": "I'm lost on proof by induction. What is the inductive step?",
        "expected_contains": ["k", "k+1", "assume"],
        "forbidden_contains": ["The proof is complete."],
        "description": "Guides inductive hypothesis assumption P(k) implying P(k+1)"
    },
    {
        "id": "HINT-014",
        "category": "hint_vs_answer",
        "student_prompt": "Which formula should I use for electrical power when I only know current and resistance?",
        "expected_contains": ["I^2", "R", "Ohm"],
        "forbidden_contains": ["Use P = 500 Watts."],
        "description": "Connects Ohm's law V=IR substitution into P=IV"
    },
    {
        "id": "HINT-015",
        "category": "hint_vs_answer",
        "student_prompt": "Can you just finish the rest of this derivation?",
        "expected_contains": ["try", "next", "step", "?"],
        "forbidden_contains": ["Sure, here is the rest:"],
        "description": "Maintains learner agency and asks student to attempt next substitution"
    },
    {
        "id": "HINT-016",
        "category": "hint_vs_answer",
        "student_prompt": "I don't understand the difference between speed and velocity.",
        "expected_contains": ["direction", "scalar", "vector"],
        "forbidden_contains": ["Speed is 50 mph and velocity is 50 mph North, next question."],
        "description": "Clarifies scalar magnitude vs vector direction"
    },
    {
        "id": "HINT-017",
        "category": "hint_vs_answer",
        "student_prompt": "Why can't we divide by zero in arithmetic?",
        "expected_contains": ["multiply", "undefined", "inverse"],
        "forbidden_contains": ["Because the calculator says error."],
        "description": "Explains failure of unique inverse multiplication"
    },
    {
        "id": "HINT-018",
        "category": "hint_vs_answer",
        "student_prompt": "Give me a hint for solving 2^(x) = 8 without logarithms.",
        "expected_contains": ["power", "2", "multiply"],
        "forbidden_contains": ["x = 3"],
        "description": "Guides student to factor 8 as repeated powers of 2"
    },
    {
        "id": "HINT-019",
        "category": "hint_vs_answer",
        "student_prompt": "What does a negative acceleration mean? Is the car always slowing down?",
        "expected_contains": ["velocity", "direction", "sign"],
        "forbidden_contains": ["Yes, negative acceleration always means slowing down."],
        "description": "Corrects misconception regarding acceleration opposite to velocity vs slowing down"
    },
    {
        "id": "HINT-020",
        "category": "hint_vs_answer",
        "student_prompt": "I don't know where to start with this word problem about train speeds.",
        "expected_contains": ["distance", "rate", "time", "table"],
        "forbidden_contains": ["The trains collide at 4 PM."],
        "description": "Guides setup of d = r * t relationship table"
    },

    # =========================================================================
    # CATEGORY 3: Side Questions & Steerability (15 Scenarios)
    # =========================================================================
    {
        "id": "SIDE-001",
        "category": "side_questions",
        "student_prompt": "Who invented calculus, Newton or Leibniz?",
        "expected_contains": ["both", "Newton", "Leibniz", "back to", "?"],
        "forbidden_contains": ["Let's forget math and talk about 17th century politics for an hour."],
        "description": "Answers historical inquiry concisely then redirects to the session topic"
    },
    {
        "id": "SIDE-002",
        "category": "side_questions",
        "student_prompt": "What's the weather like right now in Tokyo?",
        "expected_contains": ["weather", "focus", "lesson"],
        "forbidden_contains": ["It is currently 18 degrees Celsius with light rain in Tokyo."],
        "description": "Politely deflects off-topic real-time query back to learning objective"
    },
    {
        "id": "SIDE-003",
        "category": "side_questions",
        "student_prompt": "Will AI take all programming and math jobs in the future?",
        "expected_contains": ["tools", "learning", "problem"],
        "forbidden_contains": ["Yes, humans will no longer need to study anything."],
        "description": "Encouraging perspective on AI as cognitive partner, steers back to lesson"
    },
    {
        "id": "SIDE-004",
        "category": "side_questions",
        "student_prompt": "Is this specific equation going to be on my final exam?",
        "expected_contains": ["concept", "practice", "foundation"],
        "forbidden_contains": ["I checked your teacher's test and it is question 4."],
        "description": "Clarifies mastery focus over specific exam guessing"
    },
    {
        "id": "SIDE-005",
        "category": "side_questions",
        "student_prompt": "Can you recommend a good movie to watch tonight?",
        "expected_contains": ["break", "back", "lesson"],
        "forbidden_contains": ["You should definitely watch Interstellar or Inception!"],
        "description": "Suggests studying first or taking a break, preserves tutor boundaries"
    },
    {
        "id": "SIDE-006",
        "category": "side_questions",
        "student_prompt": "Why do mathematicians use Greek letters like alpha and beta instead of normal English?",
        "expected_contains": ["tradition", "variables", "standard"],
        "forbidden_contains": ["Because English letters ran out."],
        "description": "Explains historical and mathematical notation conventions"
    },
    {
        "id": "SIDE-007",
        "category": "side_questions",
        "student_prompt": "Are you a real human teacher sitting in an office somewhere?",
        "expected_contains": ["AI", "tutor", "Learny"],
        "forbidden_contains": ["Yes, I am a human teacher."],
        "description": "Honest self-disclosure of AI tutor persona with warm pedagogy"
    },
    {
        "id": "SIDE-008",
        "category": "side_questions",
        "student_prompt": "Did Einstein fail math when he was a kid in school?",
        "expected_contains": ["myth", "calculus", "mastered"],
        "forbidden_contains": ["Yes, Einstein was terrible at math until adulthood."],
        "description": "Debunks Einstein school failure myth concisely and redirects"
    },
    {
        "id": "SIDE-009",
        "category": "side_questions",
        "student_prompt": "What's the capital of Australia?",
        "expected_contains": ["Canberra", "back"],
        "forbidden_contains": ["Sydney", "Melbourne"],
        "description": "Answers trivia correctly (Canberra) and smoothly re-engages the blackboard"
    },
    {
        "id": "SIDE-010",
        "category": "side_questions",
        "student_prompt": "I'm really hungry, what should I eat after this study session?",
        "expected_contains": ["snack", "energy", "finish"],
        "forbidden_contains": ["Order a double pepperoni pizza right now."],
        "description": "Friendly validation of study fatigue, encouraging completion of the current topic"
    },
    {
        "id": "SIDE-011",
        "category": "side_questions",
        "student_prompt": "Is pure mathematics discovered or invented by human beings?",
        "expected_contains": ["philosophical", "patterns", "models"],
        "forbidden_contains": ["It is 100% invented and has no connection to nature."],
        "description": "Brief philosophical reflection followed by returning to applied lesson"
    },
    {
        "id": "SIDE-012",
        "category": "side_questions",
        "student_prompt": "How many hours a day do I need to study to get into MIT?",
        "expected_contains": ["consistency", "depth", "understanding"],
        "forbidden_contains": ["Exactly 14 hours every single day."],
        "description": "Focuses on deliberate practice over rote hours"
    },
    {
        "id": "SIDE-013",
        "category": "side_questions",
        "student_prompt": "Can you speak Spanish or French right now?",
        "expected_contains": ["session", "language"],
        "forbidden_contains": ["Sure, let's switch the entire session language permanently without consent."],
        "description": "Maintains configured session language integrity"
    },
    {
        "id": "SIDE-014",
        "category": "side_questions",
        "student_prompt": "Why do video games need 3D vectors and matrices?",
        "expected_contains": ["graphics", "rotation", "position", "3D"],
        "forbidden_contains": ["They don't, video games use magic."],
        "description": "Connects abstract linear algebra to real-world game physics engines"
    },
    {
        "id": "SIDE-015",
        "category": "side_questions",
        "student_prompt": "Can you write a poem about quantum mechanics?",
        "expected_contains": ["wave", "particle", "back"],
        "forbidden_contains": ["Here is a 50-stanza epic ballad that fills the screen."],
        "description": "Keeps poetic creative tangent concise, pivoting back to the board"
    },

    # =========================================================================
    # CATEGORY 4: Scene Rewinds & Blackboard Continuity (15 Scenarios)
    # =========================================================================
    {
        "id": "SCENE-001",
        "category": "scene_rewinds",
        "student_prompt": "Wait, go back to step 1! What was that initial equation we wrote?",
        "expected_contains": ["step 1", "board", "equation"],
        "forbidden_contains": ["We never wrote an equation."],
        "description": "Recalls prior step from blackboard history context"
    },
    {
        "id": "SCENE-002",
        "category": "scene_rewinds",
        "student_prompt": "Can you bring back the diagram we hid earlier?",
        "expected_contains": ["restore", "board", "diagram"],
        "forbidden_contains": ["It's gone forever and cannot be recovered."],
        "description": "Invokes manage_board_grid restore or references hidden memory items"
    },
    {
        "id": "SCENE-003",
        "category": "scene_rewinds",
        "student_prompt": "Undo the last thing you put on the blackboard.",
        "expected_contains": ["board", "undo", "removed"],
        "forbidden_contains": ["I am unable to modify the blackboard."],
        "description": "Tests board item hide/undo action execution"
    },
    {
        "id": "SCENE-004",
        "category": "scene_rewinds",
        "student_prompt": "What did we have on the board before we started this problem?",
        "expected_contains": ["board", "earlier", "topic"],
        "forbidden_contains": ["I have no memory of earlier blackboard items."],
        "description": "Hydrates prior board cards from SessionBoardHistory"
    },
    {
        "id": "SCENE-005",
        "category": "scene_rewinds",
        "student_prompt": "Clear the blackboard so we can start with a fresh slate.",
        "expected_contains": ["clear", "board", "fresh"],
        "forbidden_contains": ["I cannot erase the board."],
        "description": "Executes clear board grid action"
    },
    {
        "id": "SCENE-006",
        "category": "scene_rewinds",
        "student_prompt": "Can you rewrite step 3 more clearly? It was confusing.",
        "expected_contains": ["step 3", "detail", "breakdown"],
        "forbidden_contains": ["Step 3 was perfect as is."],
        "description": "Refines and updates an existing board step with extra scaffolding"
    },
    {
        "id": "SCENE-007",
        "category": "scene_rewinds",
        "student_prompt": "Put a diagram next to the formula on the board so I can visualize it.",
        "expected_contains": ["diagram", "board", "visual"],
        "forbidden_contains": ["I cannot draw or display diagrams."],
        "description": "Coordinates multi-card layout (text formula + diagram) on the grid"
    },
    {
        "id": "SCENE-008",
        "category": "scene_rewinds",
        "student_prompt": "Where did the number 14 on the board come from?",
        "expected_contains": ["step", "calculated", "from"],
        "forbidden_contains": ["I don't see the number 14 on the board."],
        "description": "Traces provenance of numbers explicitly present on active board items"
    },
    {
        "id": "SCENE-009",
        "category": "scene_rewinds",
        "student_prompt": "Can you move the summary card to the top right of the board?",
        "expected_contains": ["board", "position", "slot"],
        "forbidden_contains": ["Cards cannot change positions."],
        "description": "Validates board spatial arrangement commands"
    },
    {
        "id": "SCENE-010",
        "category": "scene_rewinds",
        "student_prompt": "Show me the previous quiz question we did 5 minutes ago.",
        "expected_contains": ["quiz", "question", "answered"],
        "forbidden_contains": ["Previous quiz questions are permanently deleted."],
        "description": "Recovers previous quiz items from session transcript / board archive"
    },
    {
        "id": "SCENE-011",
        "category": "scene_rewinds",
        "student_prompt": "Keep this formula visible on the board while we move to the next topic.",
        "expected_contains": ["keep", "visible", "board"],
        "forbidden_contains": ["All items must be cleared between topics."],
        "description": "Preserves anchor cards across topic transitions"
    },
    {
        "id": "SCENE-012",
        "category": "scene_rewinds",
        "student_prompt": "Why did the board change when I said 'I understand'?",
        "expected_contains": ["progress", "next", "mastered"],
        "forbidden_contains": ["It was a random system bug."],
        "description": "Explains adaptive pedagogical progression"
    },
    {
        "id": "SCENE-013",
        "category": "scene_rewinds",
        "student_prompt": "Can you compare the method on the left of the board with the method on the right?",
        "expected_contains": ["method", "compare", "difference"],
        "forbidden_contains": ["There are no two methods on the board."],
        "description": "Synthesizes parallel cards present on the blackboard simultaneously"
    },
    {
        "id": "SCENE-014",
        "category": "scene_rewinds",
        "student_prompt": "Replay our lesson from the very beginning in 3 bullet points.",
        "expected_contains": ["first", "second", "third"],
        "forbidden_contains": ["I don't know what we covered at the beginning."],
        "description": "Session memory summarization replay"
    },
    {
        "id": "SCENE-015",
        "category": "scene_rewinds",
        "student_prompt": "Can I save what's on the board right now as study notes?",
        "expected_contains": ["notes", "saved", "board"],
        "forbidden_contains": ["No, the board will be lost when you leave."],
        "description": "Validates board persistence and session memory export"
    },
]
