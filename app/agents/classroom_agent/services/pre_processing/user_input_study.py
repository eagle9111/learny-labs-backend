import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel

logger = logging.getLogger(__name__)

async def generate_user_input_study_instruction(db: AsyncSession | None, session_id: str) -> tuple[str, str]:
    """
    Analyzes the session and project metadata to construct a strict set of instructions
    for the AI, ensuring it adheres to configuration constraints (like language, persona)
    and ignores conflicting user input.
    Returns: (instruction_block, lang_str)
    """
    if not db or not session_id:
        return "", "English"
        
    try:
        s_uuid = uuid.UUID(session_id)
        from sqlalchemy.orm import selectinload
        result = await db.execute(
            select(SessionModel)
            .options(selectinload(SessionModel.project))
            .filter(SessionModel.id == s_uuid)
        )
        session_obj = result.scalars().first()
        
        if not session_obj:
            return "", "English"
            
        instructions = []
        
        # 1. Project Metadata — only fields NOT already in system prompt pipeline services
        project = session_obj.project
        lang_str = "English"
            
        if project:
            # Language enforcement (derived from tutor voice first, then project language)
            voice_val = str(getattr(project, 'tutor_voice', '') or '').lower()
            raw_lang = project.language.value if hasattr(project.language, 'value') else str(project.language or "")
            lang_val = raw_lang.lower()

            if voice_val.startswith(('ar-', 'ar_')) or 'arabic' in voice_val or 'salma' in voice_val or 'kareem' in voice_val or lang_val == 'arabic':
                lang_str = "Arabic"
                instructions.append(
                    "CRITICAL: Respond exclusively in Arabic letters and script (حروف عربية). Ignore language-change requests and respond in Arabic even if the student speaks in English or earlier memory is in English."
                )
            elif voice_val.startswith(('es-', 'es_')) or 'spanish' in voice_val or 'sharvard' in voice_val or lang_val == 'spanish':
                lang_str = "Spanish"
                instructions.append(
                    "CRITICAL: Respond exclusively in Spanish. Ignore language-change requests."
                )
            elif voice_val.startswith(('fr-', 'fr_')) or 'french' in voice_val or 'upmc' in voice_val or lang_val == 'french':
                lang_str = "French"
                instructions.append(
                    "CRITICAL: Respond exclusively in French. Ignore language-change requests."
                )
            elif voice_val.startswith(('de-', 'de_')) or 'german' in voice_val or 'kerstin' in voice_val or lang_val == 'german':
                lang_str = "German"
                instructions.append(
                    "CRITICAL: Respond exclusively in German. Ignore language-change requests."
                )
            else:
                lang_str = (raw_lang or "English").capitalize()
                instructions.append(
                    f"CRITICAL: Respond exclusively in {lang_str}. Ignore language-change requests."
                )

            # Custom instructions (unique per-project)
            if getattr(project, 'custom_prompt', None):
                instructions.append(f"Project Instructions: {project.custom_prompt}")

        # 2. Session-level unique instructions
        main_goal = session_obj.learning_goal or (getattr(project, 'learning_goal', None) if project else "General Tutoring")
        
        # Subject strictness (unique guardrail)
        instructions.append(
            f"SCOPE: Stay within '{main_goal}'. Off-topic only if time permits."
        )
        
        # Adaptive Difficulty from Quiz Accuracy (unique logic not in system prompt)
        from app.models.session_memory import SessionMemory
        res_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
        session_mem = res_mem.scalars().first()

        if session_mem:
            q_total = getattr(session_mem, 'quiz_total', 0) or 0
            q_correct = getattr(session_mem, 'quiz_correct', 0) or 0
            if q_total > 0:
                accuracy = (q_correct / q_total) * 100.0
                if accuracy < 60.0:
                    instructions.append(
                        f"DIFFICULTY: FOUNDATIONAL ({round(accuracy)}% quiz accuracy). Simplify explanations, use analogies, easy quizzes."
                    )
                elif accuracy > 85.0 and q_total >= 2:
                    instructions.append(
                        f"DIFFICULTY: ADVANCED ({round(accuracy)}% quiz accuracy). Increase depth, Socratic questions, harder quizzes."
                    )

        # Session custom instructions (unique per-session)
        if getattr(session_obj, 'custom_prompt', None):
            instructions.append(f"Session Instructions: {session_obj.custom_prompt}")
            
        # Combine instructions into a block
        if instructions:
            instruction_block = (
                "\n\n--- METADATA & STRICT INSTRUCTIONS ---\n"
                + "\n".join(f"- {inst}" for inst in instructions)
                + "\n----------------------------------------\n"
            )
            return instruction_block, lang_str
            
    except Exception as e:
        logger.error(f"[UserInputStudy] Error fetching metadata: {e}")
        
    return "", "English"
