from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.orm import Session as DBSession
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.session import Session, PriorKnowledgeLevel, TutorLanguage, TutorPersona
from app.models.question_analyzer import QuestionAnalyzer, Subject, GradeLevel, Curriculum
from app.models.session_document import SessionDocument
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.schemas.session import SessionResponse, SessionCreate, SessionUpdate, SessionDocumentResponse, LANGUAGE_BCP47_MAP
from app.schemas.question_analyzer import QuestionAnalyzerResponse
from app.schemas.session_transcript import SessionTranscriptResponse
from app.schemas.session_board_note import SessionBoardNoteResponse
from app.services.agent.question_analyzer_service import question_analyzer_service
from app.core.rate_limiter import limiter

router = APIRouter()

@router.get("/options")
def get_session_options(current_user: User = Depends(get_current_user)):
    return {
        "prior_knowledge": [
            {"value": e.value, "label": e.value.replace("_", " ").capitalize()}
            for e in PriorKnowledgeLevel
        ],
        "languages": [
            {
                "value": e.value,
                "label": e.value.capitalize(),
                "code": LANGUAGE_BCP47_MAP.get(e, "en-US")
            }
            for e in TutorLanguage
        ],
        "personas": [
            {"value": e.value, "label": e.value.capitalize()}
            for e in TutorPersona
        ],
        "subjects": [
            {"value": e.value, "label": e.value.replace("_", " ").title()}
            for e in Subject if e.value != "general"
        ],
        "grade_levels": [
            {"value": e.value, "label": e.value.replace("_", " ").title()}
            for e in GradeLevel if e.value != "general"
        ],
        "curriculums": [
            {"value": e.value, "label": e.value.replace("_", " ").title()}
            for e in Curriculum
        ],
    }

@router.get("/", response_model=List[SessionResponse], status_code=status.HTTP_200_OK)
def get_user_sessions(
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    sessions = db.query(Session).filter(Session.user_id == current_user.id).order_by(Session.created_at.desc()).all()
    return sessions

@router.post("/", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def create_session(
    session_data: SessionCreate,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = Session(
        user_id=current_user.id,
        name=session_data.name,
        prior_knowledge=session_data.prior_knowledge,
        language=session_data.language,
        learning_goal=session_data.learning_goal,
        tutor_persona=session_data.tutor_persona,
        max_time_minutes=session_data.max_time_minutes
    )
    db.add(db_session)
    db.commit()
    db.refresh(db_session)

    # Link standalone documents if provided
    if session_data.document_ids:
        db.query(SessionDocument).filter(
            SessionDocument.id.in_(session_data.document_ids),
            SessionDocument.user_id == current_user.id
        ).update({SessionDocument.session_id: db_session.id}, synchronize_session=False)
        db.commit()
        db.refresh(db_session)

    # Initialize question analyzer for the new session
    question_analyzer_service.get_or_create_analyzer(
        db=db,
        session=db_session,
        subject=session_data.subject,
        grade_level=session_data.grade_level,
        curriculum=session_data.curriculum
    )
    db.refresh(db_session)

    return db_session

@router.get("/{session_id}", response_model=SessionResponse, status_code=status.HTTP_200_OK)
@limiter.limit("30/minute")
def get_session(
    request: Request,
    session_id: str,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    return db_session

@router.patch("/{session_id}", response_model=SessionResponse, status_code=status.HTTP_200_OK)
@limiter.limit("20/minute")
def update_session(
    request: Request,
    session_id: str,
    session_data: SessionUpdate,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    if session_data.name is not None:
        db_session.name = session_data.name
    if session_data.learning_goal is not None:
        db_session.learning_goal = session_data.learning_goal
    if session_data.time_consumed_minutes is not None:
        db_session.time_consumed_minutes = session_data.time_consumed_minutes
    if session_data.prior_knowledge is not None:
        db_session.prior_knowledge = session_data.prior_knowledge
    if session_data.language is not None:
        db_session.language = session_data.language
    if session_data.tutor_persona is not None:
        db_session.tutor_persona = session_data.tutor_persona
    if session_data.document_ids is not None:
        db.query(SessionDocument).filter(
            SessionDocument.id.in_(session_data.document_ids),
            SessionDocument.user_id == current_user.id
        ).update({SessionDocument.session_id: db_session.id}, synchronize_session=False)
        db.commit()

    db.commit()
    db.refresh(db_session)
    return db_session

@router.get("/{session_id}/transcripts", response_model=List[SessionTranscriptResponse], status_code=status.HTTP_200_OK)
def get_session_transcripts(
    session_id: str,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    transcripts = db.query(SessionTranscript).filter(SessionTranscript.session_id == db_session.id).order_by(SessionTranscript.created_at.asc()).all()
    return transcripts

@router.get("/{session_id}/board-notes", response_model=List[SessionBoardNoteResponse], status_code=status.HTTP_200_OK)
def get_session_board_notes(
    session_id: str,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    board_notes = db.query(SessionBoardNote).filter(SessionBoardNote.session_id == db_session.id).order_by(SessionBoardNote.note_index.asc()).all()
    return board_notes

@router.get("/{session_id}/documents", response_model=List[SessionDocumentResponse], status_code=status.HTTP_200_OK)
@limiter.limit("15/minute")
def get_session_documents(
    request: Request,
    session_id: str,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    return db_session.documents

@router.get("/{session_id}/question-analyzer", response_model=Optional[QuestionAnalyzerResponse], status_code=status.HTTP_200_OK)
def get_session_question_analyzer(
    session_id: str,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    analyzer = db_session.question_analyzer
    if not analyzer:
        analyzer = QuestionAnalyzer(
            user_id=current_user.id,
            session_id=db_session.id,
            subject=None,
            grade_level=None,
            curriculum=None,
            learning_objectives=None,
            is_determined=False
        )
        db.add(analyzer)
        db.commit()
        db.refresh(analyzer)
        
    return analyzer
