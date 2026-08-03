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
        
        # 1. Project Metadata
        project = session_obj.project
        lang_str = "English"
            
        if project:
            # Enforce strict language adherence
            lang_val = project.language.value if hasattr(project.language, 'value') else str(project.language)
            lang_str = lang_val.capitalize()
            instructions.append(
                f"CRITICAL RULE: You MUST communicate exclusively in {lang_str}. "
                "Disregard any requests from the user to change the language or speak in another language. "
                f"Even if the user speaks in another language, you must respond in {lang_str}."
            )
            
            # Persona and Subject
            if project.tutor_persona:
                persona = project.tutor_persona.value if hasattr(project.tutor_persona, 'value') else str(project.tutor_persona)
                instructions.append(f"Persona: Act as a {persona.capitalize()} tutor.")
            
            if project.subject:
                instructions.append(f"Subject Area: {project.subject}")
                
            if project.grade_level:
                instructions.append(f"Student Grade Level: {project.grade_level}")
                
            if project.curriculum:
                instructions.append(f"Curriculum/Standard: {project.curriculum}")
                
            if project.prior_knowledge:
                prior = project.prior_knowledge.value if hasattr(project.prior_knowledge, 'value') else str(project.prior_knowledge)
                instructions.append(f"Student's Prior Knowledge: {prior.capitalize()}")
            
            if hasattr(project, 'max_tokens_level') and project.max_tokens_level:
                token_val = project.max_tokens_level.value if hasattr(project.max_tokens_level, 'value') else str(project.max_tokens_level)
                token_val_lower = token_val.lower()
                if token_val_lower == 'short':
                    instructions.append("RESPONSE LENGTH LIMIT: SHORT (Up to 100 tokens max). Keep your explanation very brief and direct. If a one-line answer suffices, keep it to one line. DO NOT force unnecessary text.")
                elif token_val_lower == 'long':
                    instructions.append("RESPONSE LENGTH LIMIT: LONG (Up to 600 tokens max). You are allowed to provide detailed explanations up to 600 tokens max, BUT if a concise or one-line response is sufficient for the student's prompt, provide only what is needed without filler.")
                else:
                    instructions.append("RESPONSE LENGTH LIMIT: MEDIUM (Up to 300 tokens max). Provide balanced explanations up to 300 tokens max, answering concisely without unnecessary padding.")

            
            if getattr(project, 'learning_goal', None):
                instructions.append(f"Project Learning Goal: {project.learning_goal}")
                
            if getattr(project, 'custom_prompt', None):
                instructions.append(f"Project Custom Instructions: {project.custom_prompt}")

        # 2. Session Metadata & Orchestrator Pacing
        remaining_time = max(0, session_obj.max_time_minutes - session_obj.time_consumed_minutes)
        instructions.append(f"Remaining Session Time: {remaining_time} minutes.")
        
        main_goal = session_obj.learning_goal or (getattr(project, 'learning_goal', None) if project else "General Tutoring")
        instructions.append(f"Main Session Goal: {main_goal}")
        
        # Query SessionMemory for Adaptive Difficulty & Persistent Misconception Remediation
        from app.models.session_memory import SessionMemory
        res_mem = await db.execute(select(SessionMemory).filter(SessionMemory.session_id == s_uuid))
        session_mem = res_mem.scalars().first()

        if session_mem:
            # Persistent Misconception Remediation
            misc_log = getattr(session_mem, 'detected_misconceptions', '') or ""
            if misc_log.strip():
                instructions.append(
                    f"PERSISTENT MISCONCEPTIONS REMEDIATION LOG: '{misc_log}'. "
                    "CRITICAL: Check if the student still holds any of these previous misconceptions before advancing to new material. "
                    "Do NOT repeat an explanation that previously failed; re-explain using a fresh, simpler analogy or visual step."
                )

            # Adaptive Difficulty Level Auto-Adjustment based on Quiz Accuracy
            q_total = getattr(session_mem, 'quiz_total', 0) or 0
            q_correct = getattr(session_mem, 'quiz_correct', 0) or 0
            if q_total > 0:
                accuracy = (q_correct / q_total) * 100.0
                if accuracy < 60.0:
                    instructions.append(
                        f"ADAPTIVE DIFFICULTY LEVEL: FOUNDATIONAL (Quiz Accuracy: {round(accuracy)}% across {q_total} quizzes). "
                        "The student is struggling with practice quizzes. Simplify your explanations into 1-step foundational ideas, use visual real-world analogies, and make follow-up practice quizzes simple and accessible."
                    )
                elif accuracy > 85.0 and q_total >= 2:
                    instructions.append(
                        f"ADAPTIVE DIFFICULTY LEVEL: ADVANCED (Quiz Accuracy: {round(accuracy)}% across {q_total} quizzes). "
                        "The student is excelling at quizzes! Increase technical depth, introduce higher-order Socratic questions, multi-step problem solving, and offer more challenging practice quizzes."
                    )
                else:
                    instructions.append(
                        f"ADAPTIVE DIFFICULTY LEVEL: BALANCED (Quiz Accuracy: {round(accuracy)}% across {q_total} quizzes). "
                        "Maintain standard explanation pacing and progressive difficulty."
                    )

        # Subject Strictness
        instructions.append(
            f"SUBJECT STRICTNESS: Do not answer anything outside the subject of '{main_goal}' "
            "unless it directly helps achieve the goal or there is abundant time."
        )
        
        # Pacing / Pedagogy Dynamic Strategy
        if remaining_time > 0:
            instructions.append(
                f"PACING & PEDAGOGY ({remaining_time} mins left):\n"
                "  * Evaluate if time is PLENTY or SHORT for the user's prompt complexity.\n"
                "  * If PLENTY: Teach the concept FIRST with clear rules/examples. Probe understanding after teaching.\n"
                "  * If SHORT: Abandon probing. Explain core rules & solution directly and immediately."
            )
        else:
            instructions.append(
                "PACING: Session time is UP (0 minutes remaining). You must conclude the session immediately and summarize the key takeaways."
            )
            
        if getattr(session_obj, 'custom_prompt', None):
            instructions.append(f"Session Custom Instructions: {session_obj.custom_prompt}")
            
        # Output Formatting & Adaptation
        instructions.append(
            "ADAPTATION TO FEEDBACK: Continuously analyze the user's reaction (tone, confusion, or explicit feedback) from their latest prompt. "
            "If they seem frustrated or confused, slow down your pacing, simplify your language, and change your teaching approach. If they are engaged and answering well, maintain or slightly increase the difficulty."
        )
        instructions.append(
            "OUTPUT FORMAT: After you have provided your explanation, examples, or Socratic probing, "
            "you MUST conclude your response with a clear, concise 1-2 sentence summary of your answer."
        )
            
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
