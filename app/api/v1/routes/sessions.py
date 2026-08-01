from typing import List, Optional, Union
from fastapi import APIRouter, Depends, HTTPException, status, Request, Query, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.session import Session, PriorKnowledgeLevel, TutorLanguage, TutorPersona
from app.models.project_document import ProjectDocument
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.schemas.session import SessionResponse, SessionCreate, SessionUpdate, ProjectDocumentResponse, LANGUAGE_BCP47_MAP
from app.schemas.session_transcript import SessionTranscriptResponse, PaginatedSessionTranscriptsResponse
from app.schemas.session_board_note import SessionBoardNoteResponse
from app.core.rate_limiter import limiter
from app.services.core.country_service import get_db_curriculum_options
from app.models.project import Project

router = APIRouter()

@router.get("/options")
async def get_session_options(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    curriculums = await get_db_curriculum_options(db)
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
async def get_user_sessions(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Session).filter(Session.user_id == current_user.id).order_by(Session.created_at.desc()))
    sessions = result.scalars().all()
    return list(sessions)

@router.post("/", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    session_data: SessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    db_session = Session(
        user_id=current_user.id,
        name=session_data.name,
        max_time_minutes=session_data.max_time_minutes,
        learning_goal=session_data.learning_goal
    )
    db.add(db_session)
    await db.commit()
    await db.refresh(db_session)
    return db_session

@router.get("/{session_id}", response_model=SessionResponse, status_code=status.HTTP_200_OK)
@limiter.limit("30/minute")
async def get_session(
    request: Request,
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    return db_session

@router.patch("/{session_id}", response_model=SessionResponse, status_code=status.HTTP_200_OK)
@limiter.limit("20/minute")
async def update_session(
    request: Request,
    session_id: str,
    session_data: SessionUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result.scalars().first()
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
        
    await db.commit()
    await db.refresh(db_session)
    return db_session

@router.get(
    "/{session_id}/transcripts",
    response_model=Union[PaginatedSessionTranscriptsResponse, List[SessionTranscriptResponse]],
    status_code=status.HTTP_200_OK
)
async def get_session_transcripts(
    session_id: str,
    page: Optional[int] = Query(None, ge=1),
    page_size: Optional[int] = Query(None, ge=1),
    sender: Optional[str] = Query(None),
    time_filter: Optional[str] = Query(None),
    order: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from datetime import datetime, timedelta, timezone
    
    result_session = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    query = select(SessionTranscript).filter(SessionTranscript.session_id == db_session.id)
    
    # 1. Filter by Sender
    if sender and sender != 'both':
        db_sender = 'user' if sender == 'only_me' else ('ai' if sender == 'only_ai' else sender)
        if db_sender in ['user', 'ai']:
            query = query.filter(SessionTranscript.sender == db_sender)
            
    # 2. Filter by Time Period
    if time_filter and time_filter != 'all_time':
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        if time_filter == 'today':
            today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)
            query = query.filter(SessionTranscript.created_at >= today_start)
        elif time_filter == 'yesterday':
            yesterday_start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            yesterday_end = now.replace(hour=0, minute=0, second=0, microsecond=0)
            query = query.filter(SessionTranscript.created_at >= yesterday_start, SessionTranscript.created_at < yesterday_end)
        elif time_filter == 'last_7_days':
            seven_days_ago = now - timedelta(days=7)
            query = query.filter(SessionTranscript.created_at >= seven_days_ago)

    # 3. Sort Order
    if order == 'desc':
        query = query.order_by(SessionTranscript.created_at.desc())
    else:
        query = query.order_by(SessionTranscript.created_at.asc())

    # 4. Paginate or return all
    if page is not None:
        actual_page_size = page_size if page_size is not None else 10
        # To count we need a subquery or a count query
        count_query = select(func.count()).select_from(query.subquery())
        result_count = await db.execute(count_query)
        total = result_count.scalar()
        if total is None:
            total = 0
        offset = (page - 1) * actual_page_size
        query = query.offset(offset).limit(actual_page_size)
        result_items = await db.execute(query)
        items = result_items.scalars().all()
        return PaginatedSessionTranscriptsResponse(
            items=list(items),
            total=total,
            page=page,
            page_size=actual_page_size
        )
        
    result_items = await db.execute(query)
    return list(result_items.scalars().all())

@router.delete("/{session_id}/transcripts", status_code=status.HTTP_200_OK)
async def delete_session_transcripts(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    from sqlalchemy import delete
    await db.execute(delete(SessionTranscript).where(SessionTranscript.session_id == db_session.id))
    await db.commit()
    return {"status": "success", "message": "Transcripts deleted"}

@router.get("/{session_id}/transcripts/export", status_code=status.HTTP_200_OK)
async def export_session_transcripts(
    session_id: str,
    format: str = Query("txt"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from datetime import datetime, timezone
    
    result_session = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    result_transcripts = await db.execute(select(SessionTranscript).filter(SessionTranscript.session_id == db_session.id).order_by(SessionTranscript.created_at.asc()))
    transcripts = result_transcripts.scalars().all()
    
    session_name_safe = db_session.name.replace(" ", "_").lower()
    
    if format == "json":
        import json
        data = [
            {
                "id": str(t.id),
                "sender": t.sender,
                "text": t.text,
                "created_at": t.created_at.isoformat()
            }
            for t in transcripts
        ]
        content = json.dumps(data, indent=2)
        filename = f"transcript_{session_name_safe}.json"
        media_type = "application/json"
    elif format == "md":
        content = f"# Transcript for Session: {db_session.name}\n\n"
        content += f"Generated on: {datetime.now(timezone.utc).date().isoformat()}\n\n"
        content += "---\n\n"
        for t in transcripts:
            sender_name = "You" if t.sender == "user" else "AI Tutor"
            time_str = t.created_at.strftime("%H:%M:%S")
            content += f"### **{sender_name}** _({time_str})_\n"
            content += f"{t.text}\n\n"
        filename = f"transcript_{session_name_safe}.md"
        media_type = "text/markdown"
    else:
        content = f"Transcript for Session: {db_session.name}\n"
        content += f"Generated on: {datetime.now(timezone.utc).date().isoformat()}\n"
        content += "========================================\n\n"
        for t in transcripts:
            sender_name = "You" if t.sender == "user" else "AI Tutor"
            time_str = t.created_at.strftime("%H:%M:%S")
            content += f"[{time_str}] {sender_name}:\n{t.text}\n\n"
        filename = f"transcript_{session_name_safe}.txt"
        media_type = "text/plain"
        
    headers = {
        "Content-Disposition": f"attachment; filename={filename}"
    }
    return Response(content=content, media_type=media_type, headers=headers)


@router.get("/{session_id}/board-notes", response_model=List[SessionBoardNoteResponse], status_code=status.HTTP_200_OK)
async def get_session_board_notes(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    result_notes = await db.execute(select(SessionBoardNote).filter(SessionBoardNote.session_id == db_session.id).order_by(SessionBoardNote.note_index.asc()))
    return list(result_notes.scalars().all())

@router.get("/{session_id}/documents", response_model=List[ProjectDocumentResponse], status_code=status.HTTP_200_OK)
@limiter.limit("15/minute")
async def get_session_documents(
    request: Request,
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    # Fetch Project to get documents (lazy loading won't work in async without specific configuration)
    if not db_session.project_id:
        return []
    result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == db_session.project_id))
    return list(result_docs.scalars().all())

@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(select(Session).filter(Session.id == session_id, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    await db.delete(db_session)
    await db.commit()
    return
