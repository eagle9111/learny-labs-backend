import uuid
import logging
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel

logger = logging.getLogger(__name__)

async def resolve_tts_language(db: AsyncSession | None, session_id: str) -> str:
    session_lang_code = "en-US"
    if db and session_id:
        try:
            s_uuid = uuid.UUID(session_id)
            result = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session_obj = result.scalars().first()
            if session_obj and session_obj.project_id:
                from app.models.project import Project
                result_proj = await db.execute(select(Project).filter(Project.id == session_obj.project_id))
                project_obj = result_proj.scalars().first()
                if project_obj:
                    voice_val = str(project_obj.tutor_voice or "").lower()
                    lang_val = project_obj.language.value if hasattr(project_obj.language, 'value') else str(project_obj.language or "")
                    lang_val = lang_val.lower()

                    if voice_val.startswith(('ar-', 'ar_')) or 'arabic' in voice_val or 'salma' in voice_val or 'kareem' in voice_val or lang_val == 'arabic':
                        session_lang_code = 'ar-XA'
                    elif voice_val.startswith(('es-', 'es_')) or 'spanish' in voice_val or 'sharvard' in voice_val or lang_val == 'spanish':
                        session_lang_code = 'es-ES'
                    elif voice_val.startswith(('fr-', 'fr_')) or 'french' in voice_val or 'upmc' in voice_val or lang_val == 'french':
                        session_lang_code = 'fr-FR'
                    elif voice_val.startswith(('de-', 'de_')) or 'german' in voice_val or 'kerstin' in voice_val or lang_val == 'german':
                        session_lang_code = 'de-DE'
        except Exception as e:
            logger.warning(f"Error fetching session language for TTS: {e}")
    return session_lang_code

async def resolve_max_output_tokens(db: AsyncSession | None, session_id: str) -> int:
    return 4096

import re
from app.shared.services.cache_service import cache_service
from app.shared.services.math_problem_detector import detect_math_problem

QUANT_SUBJECTS = {
    "math", "mathematics", "calculus", "algebra", "geometry", "trigonometry", "statistics"
}

NON_MATH_EXCLUSION_PATTERNS = [
    r"\bsolve\s+(?:a\s+|the\s+)?(?:conflict|dispute|crisis|mystery|crime|argument|issue|problem\s+with\s+(?:my\s+)?(?:friend|partner|boss|colleague|neighbor))\b",
    r"\bintegral\s+(?:to|part|role|element|component|aspect)\b",
    r"\bproof\s+of\s+concept\b",
    r"\b(?:living|social|fool|bullet)\s+proof\b",
    r"\bburden\s+of\s+proof\b",
    r"\bderive\s+(?:pleasure|satisfaction|meaning|benefit|comfort)\b",
]

MATH_KEYWORD_PATTERNS = [
    # English keywords with word boundaries
    r"\b(?:calculate|derivative|integral|equation|derivation|differentiate|antiderivative|simplify|factor)\b",
    r"\b(?:solve\s+problem|solve\s+for\s+[a-zA-Z]|step-by-step\s+derivation)\b",
    # Arabic math keywords
    r"(?:^|\s)(?:احسب|مشتقة|تكامل|معادلة|اشتقاق|بسط|تفاضل)(?:$|\s|\?|،)",
    # Spanish
    r"\b(?:calcular|derivada|integral|ecuaci[oó]n|diferenciar|antiderivada|simplificar)\b",
    # French
    r"\b(?:calculer|d[eé]riv[eé]e|int[eé]grale|[eé]quation|diff[eé]rencier|primitives?|simplifier)\b",
    # German
    r"\b(?:berechnen|ableitung|integral|gleichung|differenzieren|vereinfachen)\b",
]


async def resolve_temperature(db: AsyncSession | None, session_id: str, prompt: str) -> float:
    """
    Dynamically resolves temperature based on domain and intent:
    - 0.2 for turn after solve_problem is invoked, math derivations, calculations, and symbolic equations.
    - 0.7 for general conversational dialogue, humanities, creative topics, and language learning.
    """
    # 1. Turn after solve_problem tool execution
    if session_id:
        try:
            last_tool = await cache_service.get(f"session:{session_id}:last_tool")
            if last_tool == "solve_problem":
                await cache_service.delete(f"session:{session_id}:last_tool")
                return 0.2
        except Exception as e:
            logger.debug(f"Error checking last_tool for temperature: {e}")

    clean_p = (prompt or "").strip()
    if not clean_p:
        return 0.7

    # 2. Structural math detection (detect_math_problem)
    try:
        detected = detect_math_problem(clean_p)
        if detected.is_math:
            return 0.2
    except Exception as e:
        logger.debug(f"Error running detect_math_problem for temperature: {e}")

    # 3. Multilingual keywords fallback with word boundaries & non-math exclusions
    clean_for_keywords = clean_p.lower()
    for exc_pat in NON_MATH_EXCLUSION_PATTERNS:
        clean_for_keywords = re.sub(exc_pat, " ", clean_for_keywords, flags=re.IGNORECASE)

    for pat in MATH_KEYWORD_PATTERNS:
        if re.search(pat, clean_for_keywords, flags=re.IGNORECASE):
            return 0.2

    return 0.7


