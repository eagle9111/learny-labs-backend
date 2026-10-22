from google.genai import types


def get_simulation_tool() -> types.FunctionDeclaration:
    return types.FunctionDeclaration(
        name="render_simulation",
        description=(
            "Renders an interactive 2D HTML5 canvas simulation onto the student's blackboard. "
            "Provide the title, simulation_type ('physics'|'math'|'algorithm'|'chemistry'|'custom'), "
            "description, JavaScript canvas drawing code, and at most two interactive parameters. Keep one focused model and a short implementation; omit decorative panels, modes and extra scenarios. Prefer zero or one slider; add at most one custom action only when essential. "
            "Run inside an isolated Worker, with no document, window, DOM, imports, fetch or external libraries. "
            "Define init(params,state), draw(ctx,width,height,time,params,dt), and optional onAction(action,params,state). "
            "For continuous state changes use optional update(dt,params,state), called only while playing; draw should render without advancing state when dt=0. "
            "Read every slider/switch/radio from params; recompute derived values in onParamsChange(params,state) when needed. "
            "Implement every custom action in onAction. Slider ranges and defaults must be valid; radios need actual options. "
            "Do NOT include Play, Pause, or Reset buttons in parameters; the host provides built-in Play/Pause and Reset controls automatically. Only include custom actions in parameters (e.g. 'step', 'launch', 'drop'). "
            "The host owns animation; do not schedule requestAnimationFrame or timers. "
            "Draw all requested objects and labels visibly at time=0, dt=0, before Play. Keep coordinates within width/height. Use distinct colors for objects and vectors, independent of the app button palette. For dynamic or interacting models, show entities clearly before action, motion or progression during playback, and resulting state upon completion, with clear labels and consistent units. "
            "Use params.key for controls. Prefer the six-argument draw signature; legacy eight-argument draw receives canvas,state,dt after params. "
            "Submitting code does not verify browser rendering; never claim readiness before running feedback."
        ),
        parameters=types.Schema(
            type=types.Type.OBJECT,
            properties={
                "title": types.Schema(type=types.Type.STRING, description="Short simulation topic title."),
                "simulation_type": types.Schema(type=types.Type.STRING, description="Type: physics, math, algorithm, chemistry, biology, custom."),
                "description": types.Schema(type=types.Type.STRING, description="Brief description of the simulation behavior."),
                "code": types.Schema(type=types.Type.STRING, description="Executable 2D HTML5 canvas JavaScript drawing code."),
                "parameters": types.Schema(
                    type=types.Type.ARRAY,
                    items=types.Schema(
                        type=types.Type.OBJECT,
                        properties={
                            "name": types.Schema(type=types.Type.STRING, description="Label shown on control."),
                            "key": types.Schema(type=types.Type.STRING, description="Variable key matching code params."),
                            "type": types.Schema(type=types.Type.STRING, description="Control type: slider, switch, radio, or action."),
                            "min": types.Schema(type=types.Type.NUMBER, description="Minimum value."),
                            "max": types.Schema(type=types.Type.NUMBER, description="Maximum value."),
                            "default": types.Schema(any_of=[types.Schema(type=types.Type.NUMBER), types.Schema(type=types.Type.BOOLEAN), types.Schema(type=types.Type.STRING)], description="Initial value matching the control type."),
                            "options": types.Schema(type=types.Type.ARRAY, items=types.Schema(type=types.Type.STRING), description="Radio/select values."),
                            "step": types.Schema(type=types.Type.NUMBER, description="Step increment."),
                        },
                        required=["name", "key", "type"]
                    ),
                    max_items=2, description="Zero to two essential controls only. Prefer sliders; at most one custom action. Play/Pause and Reset are built in."
                ),
                "concept": types.Schema(type=types.Type.STRING, description="Optional conceptual summary of the simulation."),
                "replace_existing": types.Schema(type=types.Type.BOOLEAN, description="True only if replacing a previous simulation."),
            },
            required=["title", "code"]
        ),
    )

