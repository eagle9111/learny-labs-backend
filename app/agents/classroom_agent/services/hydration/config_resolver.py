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
                if project_obj and project_obj.language:
                    lang_val = project_obj.language.value if hasattr(project_obj.language, 'value') else str(project_obj.language)
                    if lang_val.lower() == 'spanish':
                        session_lang_code = 'es-ES'
                    elif lang_val.lower() == 'french':
                        session_lang_code = 'fr-FR'
                    elif lang_val.lower() == 'german':
                        session_lang_code = 'de-DE'
                    elif lang_val.lower() == 'arabic':
                        session_lang_code = 'ar-XA'
        except Exception as e:
            logger.warning(f"Error fetching session language for TTS: {e}")
    return session_lang_code

async def resolve_max_output_tokens(db: AsyncSession | None, session_id: str) -> int:
    return 600


