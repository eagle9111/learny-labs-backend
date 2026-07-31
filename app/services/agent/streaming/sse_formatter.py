import json

def format_sse(event_type: str, **kwargs) -> str:
    payload = {"type": event_type}
    payload.update(kwargs)
    return f"data: {json.dumps(payload)}\n\n"
