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
    return 600


