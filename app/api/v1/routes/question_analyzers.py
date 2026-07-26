from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session as DBSession
from typing import List
from uuid import UUID
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.question_analyzer import QuestionAnalyzer
from app.schemas.question_analyzer import QuestionAnalyzerResponse, QuestionAnalyzerCreate, QuestionAnalyzerUpdate

router = APIRouter()

from app.services.core.country_service import get_all_countries
from app.models.question_analyzer import Subject, GradeLevel, Curriculum

@router.get("/options", status_code=status.HTTP_200_OK)
def get_question_analyzer_options():
    """
    Returns dynamic backend enums and selection options for frontend UI:
    - subjects: Enum choices for Subject (excludes 'general', puts 'other' at end)
    - grade_levels: Enum choices for GradeLevel
    - curriculums: Global country curriculums
    """
    subjects_list = []
    other_item = None

    for item in Subject:
        if item.value in ["general"]:
            continue
        if item.value == "other":
            other_item = {
                "value": "other",
                "label": "Other (Custom...)"
            }
        else:
            subjects_list.append({
                "value": item.value,
                "label": item.value.replace("_", " ").title()
            })

    if other_item:
        subjects_list.append(other_item)

    grade_levels = [
        {
            "value": item.value,
            "label": item.value.replace("_", " ").title()
        }
        for item in GradeLevel
        if item.value != "general"
    ]

    countries = get_all_countries()

    return {
        "subjects": subjects_list,
        "grade_levels": grade_levels,
        "curriculums": countries
    }

@router.get("/curriculums/countries", status_code=status.HTTP_200_OK)
def get_curriculum_countries():
    """
    Returns list of supported curriculum countries with flag emoji, name, and code.
    """
    return get_all_countries()

@router.get("/", response_model=List[QuestionAnalyzerResponse], status_code=status.HTTP_200_OK)
def get_user_question_analyzers(
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    analyzers = db.query(QuestionAnalyzer).filter(QuestionAnalyzer.user_id == current_user.id).order_by(QuestionAnalyzer.created_at.desc()).all()
    return analyzers

@router.post("/", response_model=QuestionAnalyzerResponse, status_code=status.HTTP_201_CREATED)
def create_question_analyzer(
    analyzer_data: QuestionAnalyzerCreate,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    # Determine if all values are provided to set is_determined
    is_determined = bool(
        analyzer_data.subject and
        analyzer_data.grade_level and
        analyzer_data.curriculum and
        analyzer_data.learning_objectives
    )
    
    db_analyzer = QuestionAnalyzer(
        user_id=current_user.id,
        session_id=analyzer_data.session_id,
        subject=analyzer_data.subject,
        grade_level=analyzer_data.grade_level,
        curriculum=analyzer_data.curriculum,
        learning_objectives=analyzer_data.learning_objectives,
        is_determined=is_determined
    )
    db.add(db_analyzer)
    db.commit()
    db.refresh(db_analyzer)
    return db_analyzer

@router.get("/{analyzer_id}", response_model=QuestionAnalyzerResponse, status_code=status.HTTP_200_OK)
def get_question_analyzer(
    analyzer_id: UUID,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    analyzer = db.query(QuestionAnalyzer).filter(
        QuestionAnalyzer.id == analyzer_id,
        QuestionAnalyzer.user_id == current_user.id
    ).first()
    if not analyzer:
        raise HTTPException(status_code=404, detail="Question analyzer not found")
    return analyzer

@router.patch("/{analyzer_id}", response_model=QuestionAnalyzerResponse, status_code=status.HTTP_200_OK)
def update_question_analyzer(
    analyzer_id: UUID,
    analyzer_data: QuestionAnalyzerUpdate,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    analyzer = db.query(QuestionAnalyzer).filter(
        QuestionAnalyzer.id == analyzer_id,
        QuestionAnalyzer.user_id == current_user.id
    ).first()
    if not analyzer:
        raise HTTPException(status_code=404, detail="Question analyzer not found")
        
    if analyzer_data.subject is not None:
        analyzer.subject = analyzer_data.subject
    if analyzer_data.grade_level is not None:
        analyzer.grade_level = analyzer_data.grade_level
    if analyzer_data.curriculum is not None:
        analyzer.curriculum = analyzer_data.curriculum
    if analyzer_data.learning_objectives is not None:
        analyzer.learning_objectives = analyzer_data.learning_objectives
        
    analyzer.is_determined = bool(
        analyzer.subject and
        analyzer.grade_level and
        analyzer.curriculum and
        analyzer.learning_objectives
    )
    
    db.commit()
    db.refresh(analyzer)
    return analyzer
