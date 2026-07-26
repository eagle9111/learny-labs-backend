import uuid
from typing import Optional, Any, Type
from sqlalchemy.orm import Session as DBSession
from app.models.session import Session as SessionModel, PriorKnowledgeLevel
from app.models.question_analyzer import QuestionAnalyzer, Subject, GradeLevel, Curriculum

def safe_parse_enum(val: Any, enum_cls: Type[Any]) -> Optional[Any]:
    if not val:
        return None
    if isinstance(val, enum_cls):
        return val
    val_str = str(val).strip().lower()
    try:
        return enum_cls(val_str)
    except ValueError:
        # Fallback to name match
        for item in enum_cls:
            if item.value == val_str or item.name.lower() == val_str:
                return item
        return None

def infer_subject_from_goal(goal_text: str) -> Subject:
    if not goal_text:
        return Subject.GENERAL
    gt = goal_text.lower()
    if "calculus" in gt or "integral" in gt or "derivative" in gt:
        return Subject.CALCULUS
    if "math" in gt or "algebra" in gt or "geometry" in gt or "equation" in gt or "fraction" in gt:
        return Subject.MATH
    if "physics" in gt or "mechanic" in gt or "force" in gt or "velocity" in gt:
        return Subject.PHYSICS
    if "chemistry" in gt or "reaction" in gt or "molecule" in gt:
        return Subject.CHEMISTRY
    if "biology" in gt or "cell" in gt or "dna" in gt or "organ" in gt:
        return Subject.BIOLOGY
    if "program" in gt or "code" in gt or "python" in gt or "javascript" in gt or "web" in gt:
        return Subject.PROGRAMMING
    if "history" in gt or "war" in gt:
        return Subject.HISTORY
    if "english" in gt or "reading" in gt or "essay" in gt:
        return Subject.ENGLISH
    return Subject.GENERAL

class QuestionAnalyzerService:
    @staticmethod
    def get_or_create_analyzer(
        db: DBSession,
        session: SessionModel,
        subject: Optional[Subject] = None,
        grade_level: Optional[GradeLevel] = None,
        curriculum: Optional[Curriculum] = None
    ) -> QuestionAnalyzer:
        """
        Retrieves existing QuestionAnalyzer for session, or analyzes the initial session prompt/fields
        to populate a new row.
        """
        analyzer = db.query(QuestionAnalyzer).filter(QuestionAnalyzer.session_id == session.id).first()
        if analyzer:
            return analyzer

        goal_text = session.learning_goal.strip() if (session.learning_goal and session.learning_goal.strip()) else None

        inferred_subject = subject
        inferred_grade_level = grade_level
        inferred_curriculum = curriculum
        inferred_learning_objectives: Optional[str] = None

        is_determined = bool(
            subject and
            grade_level and
            curriculum and
            inferred_learning_objectives
        )

        analyzer = QuestionAnalyzer(
            user_id=session.user_id,
            session_id=session.id,
            subject=inferred_subject,
            grade_level=inferred_grade_level,
            curriculum=inferred_curriculum,
            learning_objectives=inferred_learning_objectives,
            is_determined=is_determined
        )

        db.add(analyzer)
        db.commit()
        db.refresh(analyzer)
        return analyzer

    @staticmethod
    def update_analysis(
        db: DBSession,
        session_id: uuid.UUID | str,
        subject: Optional[str] = None,
        grade_level: Optional[str] = None,
        curriculum: Optional[str] = None,
        learning_objectives: Optional[str] = None
    ) -> QuestionAnalyzer:
        """
        Updates QuestionAnalyzer table row for the given session with AI analyzed answers.
        Sets is_determined = True when subject, grade_level, curriculum, and learning_objectives are all provided.
        """
        if isinstance(session_id, str):
            session_uuid = uuid.UUID(session_id)
        else:
            session_uuid = session_id

        analyzer = db.query(QuestionAnalyzer).filter(QuestionAnalyzer.session_id == session_uuid).first()
        if not analyzer:
            session = db.query(SessionModel).filter(SessionModel.id == session_uuid).first()
            if not session:
                raise ValueError("Session not found")
            analyzer = QuestionAnalyzer(session_id=session_uuid, user_id=session.user_id)
            db.add(analyzer)

        # Parse inputs
        parsed_subject = safe_parse_enum(subject, Subject) if subject else None
        parsed_grade = safe_parse_enum(grade_level, GradeLevel) if grade_level else None
        parsed_curriculum = safe_parse_enum(curriculum, Curriculum) if curriculum else None

        # Update fields when provided
        if parsed_subject is not None:
            analyzer.subject = parsed_subject
        if parsed_grade is not None:
            analyzer.grade_level = parsed_grade
        if parsed_curriculum is not None:
            analyzer.curriculum = parsed_curriculum
        if learning_objectives is not None and learning_objectives.strip():
            analyzer.learning_objectives = learning_objectives.strip()

        analyzer.is_determined = bool(
            analyzer.subject and
            analyzer.grade_level and
            analyzer.curriculum and
            analyzer.learning_objectives
        )

        db.commit()
        db.refresh(analyzer)
        return analyzer

question_analyzer_service = QuestionAnalyzerService()
