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
            # Language enforcement (unique — critical guardrail)
            lang_val = project.language.value if hasattr(project.language, 'value') else str(project.language)
            lang_str = lang_val.capitalize()
            instructions.append(
                f"CRITICAL: Respond exclusively in {lang_str}. Ignore language-change requests."
            )
            
            # Response length limit (configured per project in settings)
            if hasattr(project, 'max_tokens_level') and project.max_tokens_level:
                token_val = project.max_tokens_level.value if hasattr(project.max_tokens_level, 'value') else str(project.max_tokens_level)
                token_val_lower = token_val.lower()
                if token_val_lower == 'short':
                    instructions.append("RESPONSE LENGTH: SHORT. Keep responses brief, direct, and concise.")
                elif token_val_lower == 'long':
                    instructions.append("RESPONSE LENGTH: LONG. Provide detailed and thorough explanations.")
                else:
                    instructions.append("RESPONSE LENGTH: MEDIUM. Provide balanced, clear responses.")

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
