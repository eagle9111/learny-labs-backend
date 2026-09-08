from google.genai import types

def get_simulation_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_simulation",
        description=(
            "Displays a MINIMAL real-time HTML5 Canvas visual simulation on the student's blackboard. "
            "RULES: 1) Keep canvas drawing code UNDER 35 lines — simple shapes, lines, arcs, and text ONLY. "
            "2) DYNAMIC RESPONSIVENESS: The canvas resizes dynamically (mobile 360px to desktop 1200px). ALWAYS distribute objects, particles, and drawings across the full 'width' and 'height' (e.g. x = Math.random() * (width - 40) + 20, centerX = width / 2). NEVER hardcode fixed pixel widths like 300 or 400 that leave half the screen blank. "
            "3) HIGH CONTRAST: The canvas background is dark (#09090b). Use bright, visible colors (#f8fafc for text, #38bdf8, #fbbf24, #4ade80, #f87171). NEVER use dark gray or black text. "
            "4) NO complex physics engines or heavy multi-object simulations. "
            "5) ONLY use this tool when the concept genuinely benefits from real-time interactive animation (e.g., wave motion, pendulum, optics, radioactive decay). "
            "6) For static diagrams or flowcharts use `mermaid_diagram`, for data plots use `json_chart`. "
            "7) Avoid requestAnimationFrame or setTimeout inside code body — the runtime calls your code every frame."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "title": types.Schema(
                    type=types.Type.STRING,
                    description="Clear title of the visual simulation."
                ),
                "simulation_type": types.Schema(
                    type=types.Type.STRING,
                    description="Domain or concept tag for the simulation."
                ),
                "description": types.Schema(
                    type=types.Type.STRING,
                    description="Brief explanation of what the visual simulation demonstrates and how adjusting the slider parameters changes the behavior."
                ),
                "code": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "REQUIRED executable JavaScript HTML5 Canvas drawing loop code body. "
                        "Executed every frame with arguments: (ctx, width, height, time, params). "
                        "- 'ctx': CanvasRenderingContext2D instance. "
                        "- 'width', 'height': dynamic canvas dimensions in pixels (RESPONSIVE: always scale positions to fill width and height!). "
                        "- 'time': elapsed time in seconds. "
                        "- 'params': JavaScript object containing parameter slider values keyed by parameter key. "
                        "Write clean standard JavaScript canvas drawing statements. State variables declared at the top persist across frames."
                    )
                ),
                "parameters": types.Schema(
                    type=types.Type.ARRAY,
                    description=(
                        "Optional array defining dynamic interactive controls for the student. "
                        "If the simulation is purely visual/observational with no need for controls, pass an empty array []. "
                        "Choose the control type suited for the action: 'button' for triggers (Launch, Drop, Pulse), "
                        "'switch' for booleans (Gravity, Show Vectors), 'radio' for modes (Wave type, Medium), "
                        "or 'slider' for continuous numbers."
                    ),
                    items=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "name": types.Schema(type=types.Type.STRING, description="Display name for the control"),
                            "key": types.Schema(type=types.Type.STRING, description="Variable key used in params[key]"),
                            "type": types.Schema(
                                type=types.Type.STRING,
                                description="Control type: 'slider', 'button', 'switch' (or 'toggle'), 'radio' (or 'select'). Defaults to 'slider'."
                            ),
                            "min": types.Schema(type=types.Type.NUMBER, description="Minimum value (for sliders)"),
                            "max": types.Schema(type=types.Type.NUMBER, description="Maximum value (for sliders)"),
                            "default": types.Schema(type=types.Type.STRING, description="Default value (number, boolean string 'true'/'false', or string choice)"),
                            "step": types.Schema(type=types.Type.NUMBER, description="Step increment (for sliders)"),
                            "unit": types.Schema(type=types.Type.STRING, description="Measurement unit (for sliders)"),
                            "options": types.Schema(
                                type=types.Type.ARRAY,
                                description="List of string choices (for radio/select controls)",
                                items=types.Schema(type=types.Type.STRING)
                            )
                        },
                        required=["name", "key"]
                    )
                )
            },
            required=["title", "simulation_type", "description", "code"]
        )
    )


