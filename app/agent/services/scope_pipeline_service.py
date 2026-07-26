from typing import Tuple, Optional
from app.models.session import Session as SessionModel
from app.models.question_analyzer import QuestionAnalyzer

class ScopePipelineService:
    @staticmethod
    def build_scope_prompt(session: SessionModel, analyzer: Optional[QuestionAnalyzer]) -> Tuple[str, str]:
        """
        Evaluates the DB QuestionAnalyzer state.
        If analyzer.is_determined is True, builds the Fast Path (0-overhead, skips scoping).
        If False, identifies ONLY null DB fields and builds the Slow Path directive for tool patching.
        Returns: (scope_prompt_text, null_fields_csv_text)
        """
        is_determined = analyzer.is_determined if analyzer else False

        subject_val = analyzer.subject.value if (analyzer and analyzer.subject) else None
        grade_val = analyzer.grade_level.value if (analyzer and analyzer.grade_level) else None
        curriculum_val = analyzer.curriculum.value if (analyzer and analyzer.curriculum) else None
        objectives_val = (
            analyzer.learning_objectives.strip() 
            if (analyzer and analyzer.learning_objectives and analyzer.learning_objectives.strip()) 
            else None
        )

        if is_determined:
            scope_text = f"""SESSION METADATA (FULLY DETERMINED IN DB):
- Subject: {subject_val}
- Grade Level: {grade_val}
- Curriculum: {curriculum_val}
- Learning Objectives: {objectives_val}
- DB Status: DETERMINED

DATABASE RE-SYNC PROTOCOL:
If the student ever corrects, clarifies, or updates their Grade Level, Subject, Curriculum, or Objectives (e.g., "I'm in university", "Change subject to Physics"), YOU MUST IMMEDIATELY CALL `record_question_analysis` TO PERSIST THE CORRECTION TO THE DATABASE! DO NOT RELY ON CHAT MEMORY ALONE."""
            return scope_text, ""

        null_fields = []
        if not subject_val: null_fields.append("subject")
        if not grade_val: null_fields.append("grade_level")
        if not curriculum_val: null_fields.append("curriculum")
        if not objectives_val: null_fields.append("learning_objectives")

        null_text = ", ".join(null_fields)
        scope_text = f"""SESSION METADATA (INCOMPLETE DB SCOPE):
- Learning Goal: {session.learning_goal or ''}
- Known Subject: {subject_val or 'NULL'}
- Known Grade Level: {grade_val or 'NULL'}
- Known Curriculum: {curriculum_val or 'NULL'}
- Known Objectives: {objectives_val or 'NULL'}
- NULL Fields in DB: {null_text}

MANDATORY DATABASE SCOPING PROTOCOL:
1. Examine student prompt, goal, and documents to extract missing NULL fields ({null_text}).
2. YOU MUST CALL `record_question_analysis({null_text})` IMMEDIATELY ON THIS TURN TO PATCH THE DATABASE.
3. DO NOT OUTPUT ANY TEXT CHAT, GREETINGS, OR LESSON EXPLANATIONS UNTIL `record_question_analysis` HAS BEEN EXECUTED!
4. If a missing field is un-inferrable, ask 1 direct question to get missing info, then invoke `record_question_analysis` as soon as user answers."""

        return scope_text, null_text

scope_pipeline_service = ScopePipelineService()
