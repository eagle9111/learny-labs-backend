import logging
from google import genai
from app.core.config import get_settings
from app.core.llm import get_llm_service, llm_service

logger = logging.getLogger(__name__)

# Silent noisy libraries
logging.getLogger("google.genai").setLevel(logging.WARNING)

_client = None

def get_llm_client() -> genai.Client:
    """
    Retrieves or initializes the centralized google-genai client.
    Maintained for backwards-compatibility and multimodal/embedding utilities.
    """
    global _client
    if _client is None:
        settings = get_settings()
        api_key = settings.GEMINI_API_KEY
        if not api_key:
            raise ValueError("GEMINI_API_KEY is not configured in backend .env file")
        _client = genai.Client(api_key=api_key)
    return _client

__all__ = ["get_llm_client", "get_llm_service", "llm_service"]
