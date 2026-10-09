import logging
from typing import Optional
from app.core.config import get_settings

logger = logging.getLogger("app.agent.observability")

_langfuse_client = None
_langfuse_initialized = False


def _get_langfuse_client():
    global _langfuse_client, _langfuse_initialized
    if _langfuse_initialized:
        return _langfuse_client

    settings = get_settings()
    if settings.LANGFUSE_PUBLIC_KEY and settings.LANGFUSE_SECRET_KEY:
        try:
            from langfuse import Langfuse
            _langfuse_client = Langfuse(
                public_key=settings.LANGFUSE_PUBLIC_KEY,
                secret_key=settings.LANGFUSE_SECRET_KEY,
                host=settings.LANGFUSE_HOST or "https://cloud.langfuse.com",
            )
            logger.info("🔭 [Observability] Langfuse tracing client initialized successfully.")
        except Exception as e:
            logger.warning(f"🔭 [Observability] Failed to initialize Langfuse client: {e}")
            _langfuse_client = None
    else:
        _langfuse_client = None

    _langfuse_initialized = True
    return _langfuse_client


def trace_turn(
    session_id: str,
    prompt: str,
    ai_response: str,
    input_tokens: int,
    output_tokens: int,
    tools_called: list,
    metadata: Optional[dict] = None
):
    """
    Emits a clean, readable turn completion summary to stdout and logs
    structured trace to Langfuse if configured.
    """
    short_sess = session_id[:8] if session_id else "unknown"
    tools_str = ", ".join(tools_called) if tools_called else "none"
    logger.info(
        f"✔ [AI Turn Complete] session={short_sess}... | "
        f"tokens: in={input_tokens} out={output_tokens} total={input_tokens + output_tokens} | "
        f"tools={tools_str}"
    )

    client = _get_langfuse_client()
    if client:
        try:
            meta = metadata or {}
            meta.update({
                "tools_called": tools_called,
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "total_tokens": input_tokens + output_tokens,
            })
            trace_fn = getattr(client, "trace", None)
            start_obs_fn = getattr(client, "start_observation", None)
            if callable(start_obs_fn):
                obs = start_obs_fn(
                    name="classroom_tutor_turn",
                    as_type="generation",
                    input=prompt,
                    output=ai_response,
                    metadata=meta,
                    model=get_settings().PRIMARY_LLM_PROVIDER,
                    usage_details={
                        "input": input_tokens,
                        "output": output_tokens,
                        "total": input_tokens + output_tokens,
                    },
                )
                end_fn = getattr(obs, "end", None)
                if callable(end_fn):
                    end_fn()
            elif callable(trace_fn):
                trace = trace_fn(
                    name="classroom_tutor_turn",
                    session_id=session_id,
                    input=prompt,
                    output=ai_response,
                    metadata=meta,
                )
                gen_fn = getattr(trace, "generation", None)
                if callable(gen_fn):
                    gen_fn(
                        name="tutor_response",
                        model=get_settings().PRIMARY_LLM_PROVIDER,
                        input=prompt,
                        output=ai_response,
                        usage={
                            "input": input_tokens,
                            "output": output_tokens,
                            "total": input_tokens + output_tokens,
                        }
                    )
            flush_fn = getattr(client, "flush", None)
            if callable(flush_fn):
                flush_fn()
        except Exception as lf_err:
            logger.debug(f"[Observability] Error sending trace to Langfuse: {lf_err}")
