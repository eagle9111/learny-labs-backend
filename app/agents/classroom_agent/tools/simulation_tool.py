from google.genai import types

def get_simulation_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_simulation",
        description=(
            "Displays a MINIMAL real-time HTML5 Canvas visual simulation on the student's blackboard. "
            "RULES: 1) Keep canvas drawing code UNDER 30 lines — simple shapes, lines, arcs, and text ONLY. "
            "2) NO complex physics engines, particle systems, or multi-object simulations. "
            "3) ONLY use this tool when the concept genuinely benefits from real-time interactive animation (e.g., wave motion, pendulum, optics). "
            "4) For static diagrams, flowcharts, or data plots, use `mermaid_diagram` or `json_chart` instead — they are faster and more reliable. "
            "5) Write clean, standard JavaScript canvas API calls (fillRect, arc, beginPath, lineTo, stroke, fillText). "
            "6) Avoid requestAnimationFrame or setTimeout inside the code body — the runtime already calls your code every frame."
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
                        "- 'width', 'height': canvas dimensions in pixels. "
                        "- 'time': elapsed time in seconds. "
                        "- 'params': JavaScript object containing parameter slider values keyed by parameter key. "
                        "Write clean standard JavaScript canvas drawing statements without function declaration wrappers or markdown backticks."
                    )
                ),
                "parameters": types.Schema(
                    type=types.Type.ARRAY,
                    description=(
                        "REQUIRED array defining interactive sliders for the student. "
                        "Each parameter MUST have a unique 'key' matching the variable used in params[key] inside your canvas code."
                    ),
                    items=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "name": types.Schema(type=types.Type.STRING, description="Display name"),
                            "key": types.Schema(type=types.Type.STRING, description="Variable key"),
                            "min": types.Schema(type=types.Type.NUMBER),
                            "max": types.Schema(type=types.Type.NUMBER),
                            "default": types.Schema(type=types.Type.NUMBER),
                            "step": types.Schema(type=types.Type.NUMBER),
                            "unit": types.Schema(type=types.Type.STRING)
                        },
                        required=["name", "key", "min", "max", "default", "step"]
                    )
                )
            },
            required=["title", "simulation_type", "description", "code", "parameters"]
        )
    )


