from google.genai import types

def get_simulation_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_simulation",
        description=(
            "Generates and displays a real-time, high-quality interactive HTML5 visual simulation widget on the student's blackboard. "
            "USE THIS PROACTIVELY whenever a concept (Physics, Math, Chemistry, Computer Science, Biology, Logic, Manifolds, Vector Fields) is best understood through interactive motion, "
            "canvas animations, graphs, or controllable parameter sliders (e.g. parallel transport, projectile motion, double pendulum, sorting visualization, wave superposition, orbit, circuits, math plots). "
            "EVERY parameter slider key in parameters_json MUST directly alter the visual animation in real time."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "title": types.Schema(
                    type=types.Type.STRING,
                    description="Clear, engaging title of the simulation (e.g. 'Parallel Transport & Coordinate Charts')"
                ),
                "simulation_type": types.Schema(
                    type=types.Type.STRING,
                    description="Category of simulation: 'physics', 'math_graph', 'algorithm', 'chemistry', 'waves', 'custom_canvas', 'transport'"
                ),
                "description": types.Schema(
                    type=types.Type.STRING,
                    description="Brief guide for the student explaining what the simulation demonstrates and how adjusting each slider control changes the physical or mathematical behavior."
                ),
                "code": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "JavaScript HTML5 Canvas drawing loop code. "
                        "When provided, executable code is run every frame with arguments: (ctx, width, height, time, params). "
                        "Access slider values directly via params[key] (e.g. 'ctx.arc(params.position, 100, params.radius, 0, Math.PI*2);')."
                    )
                ),
                "parameters_json": types.Schema(
                    type=types.Type.STRING,
                    description=(
                        "JSON string array defining interactive sliders/controls for the student. "
                        "Each parameter MUST have a unique 'key' matching the physical/mathematical variables (e.g. 'curvature', 'pathPosition', 'gravity', 'velocity', 'amplitude'). "
                        "e.g. '[{\"name\":\"Coordinate Curvature\",\"key\":\"curvature\",\"min\":0,\"max\":2,\"default\":0.5,\"step\":0.05},{\"name\":\"Path Position\",\"key\":\"pathPosition\",\"min\":0,\"max\":100,\"default\":50,\"step\":1}]'"
                    )
                )
            },
            required=["title", "simulation_type", "description"]
        )
    )
