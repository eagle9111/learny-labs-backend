import logging
import json
from datetime import datetime, timezone

logger = logging.getLogger("app.agent.observability")


def trace_turn(session_id: str, prompt: str, ai_response: str, input_tokens: int, output_tokens: int, tools_called: list):
    """
    Emit a structured JSON trace to stdout via the standard logging framework.
    This is safe for multi-worker (Gunicorn) deployments since each worker
    writes to its own stdout stream, captured by the deployment platform
    (Docker, systemd, CloudWatch, etc.) without file interleaving or corruption.
    """
    log_entry = {
        "event": "agent_turn_trace",
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "prompt_length": len(prompt),
        "response_length": len(ai_response),
        "input_tokens": input_tokens,
        "output_tokens": output_tokens,
        "total_tokens": input_tokens + output_tokens,
        "tools_called": tools_called
    }
    logger.info(json.dumps(log_entry))
