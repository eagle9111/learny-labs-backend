"""Preflight syntax/contract checks; never executes generated JavaScript on the server."""
import asyncio
import json
import math
import re
import shutil
from typing import Any


def wrap_simulation_code(code: str) -> str:
    """Keep model functions intact; the browser owns init and draw invocation."""
    return code.strip()


async def validate_simulation(code: str, controls: list[dict[str, Any]]) -> str | None:
    if len(controls) > 2:
        return 'Simplify the simulation to at most two essential controls. The host already provides Play/Pause and Reset.'
    if sum(control.get('type') in {'action', 'button'} for control in controls) > 1:
        return 'Use at most one custom action. Prefer built-in playback and one essential slider.'
    if len(code) > 100_000:
        return 'Simulation exceeds the supported code size.'
    if not re.search(r'\bctx\s*(?:\.\s*(?:fill|stroke|draw|putImageData|arc|rect)|\[)', code):
        return 'Simulation has no canvas drawing operations. Supply executable code that draws the requested model.'
    if re.search(r'\bwhile\s*\(\s*(?:true|1)\s*\)|\bfor\s*\(\s*;\s*;\s*\)', code):
        return 'Unbounded loops would freeze rendering. Advance model state in bounded draw steps.'
    if re.search(r'\b(?:requestAnimationFrame|setInterval|setTimeout)\s*\(', code):
        return 'The host owns animation. Remove animation callbacks and timers; use draw and optional update(dt,params,state).'
    if re.search(r'\b(?:document|window)\s*(?:\.|\[)', code):
        return 'Simulation runs in a Worker without document or window. Use ctx, canvas, params and state.'
    keys = [str(control['key']) for control in controls]
    if len(set(keys)) != len(keys):
        return 'Control keys must be unique.'
    host_actions = {'reset', 'restart', 'play', 'pause', 'start', 'stop'}
    for control in controls:
        key = str(control.get('key', ''))
        control_type = control.get('type', 'slider')
        if control_type not in {'slider', 'switch', 'toggle', 'radio', 'select', 'action', 'button'}:
            return f"Control '{key}' has an unsupported type."
        if control_type == 'slider':
            try:
                values = [control.get('min', 0), control.get('max', 100), control.get('step', 1), control.get('default', control.get('min', 0))]
                if any(isinstance(value, bool) for value in values):
                    raise ValueError()
                minimum, maximum, step, default = map(float, values)
                if not all(math.isfinite(value) for value in (minimum, maximum, step, default)) or minimum >= maximum or step <= 0 or not minimum <= default <= maximum:
                    raise ValueError()
            except (ValueError, TypeError, OverflowError):
                return f"Control '{key}' needs a valid min/max range, positive step and in-range default."
        if control_type in {'radio', 'select'}:
            options = control.get('options')
            if not isinstance(options, list) or not options or not all(isinstance(option, str) for option in options):
                return f"Control '{key}' needs nonempty string options."
            if control.get('default', options[0]) not in options:
                return f"Control '{key}' default must match one of its options."
        if control_type in ('action', 'button') and (key.lower() in host_actions or re.search(r'\bonAction\s*(?:\(|=)', code)):
            continue
        # Require property access (including aliases such as p.speed) or
        # destructuring rather than a standalone key. This is preflight only.
        escaped_key = re.escape(key)
        usage = r'(?:\.\s*' + escaped_key + r'\b|\[\s*[\'\"]' + escaped_key + r'[\'\"]\s*\]|[{,]\s*' + escaped_key + r'\s*[,}:=])'
        if not re.search(usage, code):
            return f"Control '{key}' is unused in the simulation code."

    # Compile only: generated code must never inherit backend process access.
    node = shutil.which('node')
    if not node:
        return 'Simulation syntax validation is unavailable. Node.js must be installed.'
    if node:
        node_script = (
            "let s='';process.stdin.on('data',c=>s+=c);"
            "process.stdin.on('end',()=>{try{"
            "globalThis.state={};globalThis.w=800;globalThis.h=600;globalThis.time=0;globalThis.dt=0;"
            "new Function('ctx','canvas','params','width','height',JSON.parse(s).code);"
            "}catch(e){process.stderr.write('JavaScript syntax error: '+e.message);process.exitCode=1;}});"
        )
        process = await asyncio.create_subprocess_exec(
            node, '-e', node_script,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        payload = json.dumps({"code": code})
        try:
            _, errors = await asyncio.wait_for(process.communicate(payload.encode()), timeout=5)
        except (asyncio.TimeoutError, asyncio.CancelledError) as error:
            process.kill()
            await process.wait()
            if isinstance(error, asyncio.CancelledError):
                raise
            return 'Simulation syntax validation timed out.'
        if process.returncode:
            return errors.decode(errors='replace')[:300]
    return None
