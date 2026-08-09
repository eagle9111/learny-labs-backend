import logging
import json
from datetime import datetime, timezone

logger = logging.getLogger("app.agent.observability")


def trace_turn(session_id: str, prompt: str, ai_response: str, input_tokens: int, output_tokens: int, tools_called: list):
    """
    Emits a clean, readable turn completion summary to stdout.
    """
    short_sess = session_id[:8] if session_id else "unknown"
    tools_str = ", ".join(tools_called) if tools_called else "none"
    logger.info(
        f"✔ [AI Turn Complete] session={short_sess}... | "
        f"tokens: in={input_tokens} out={output_tokens} total={input_tokens + output_tokens} | "
        f"tools={tools_str}"
    )
