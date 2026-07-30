from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status, Request
from sqlalchemy.orm import Session as DBSession
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.session import Session, PriorKnowledgeLevel, TutorLanguage, TutorPersona
from app.models.project_document import ProjectDocument
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.schemas.session import SessionResponse, SessionCreate, SessionUpdate, ProjectDocumentResponse, LANGUAGE_BCP47_MAP
from app.schemas.session_transcript import SessionTranscriptResponse
from app.schemas.session_board_note import SessionBoardNoteResponse
from app.core.rate_limiter import limiter
from app.services.core.country_service import get_db_curriculum_options

router = APIRouter()

@router.get("/options")
def get_session_options(
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    curriculums = get_db_curriculum_options(db)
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
        "grade_levels": [
            {"value": f"Grade {i}", "label": f"Grade {i}"}
            for i in range(1, 13)
        ] + [
            {"value": "University", "label": "University"},
            {"value": "Institute", "label": "Institute"}
        ],
        "curriculums": [
            {"value": c.code, "label": c.label}
            for c in curriculums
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
        max_time_minutes=session_data.max_time_minutes,
        learning_goal=session_data.learning_goal,
        custom_prompt=session_data.custom_prompt
    )
    db.add(db_session)
    db.commit()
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
    if session_data.time_consumed_minutes is not None:
        db_session.time_consumed_minutes = session_data.time_consumed_minutes
    if session_data.max_time_minutes is not None:
        db_session.max_time_minutes = session_data.max_time_minutes
    if session_data.learning_goal is not None:
        db_session.learning_goal = session_data.learning_goal
    if session_data.custom_prompt is not None:
        db_session.custom_prompt = session_data.custom_prompt
        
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

@router.get("/{session_id}/documents", response_model=List[ProjectDocumentResponse], status_code=status.HTTP_200_OK)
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
    return db_session.project.documents if db_session.project else []
