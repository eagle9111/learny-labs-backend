import logging
import re
from uuid import UUID
from typing import List, Optional, Union, cast
from fastapi import APIRouter, Depends, HTTPException, status, Request, Query, Response, BackgroundTasks
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, or_, delete
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.session import Session, PriorKnowledgeLevel, TutorLanguage, TutorPersona
from app.models.project_document import ProjectDocument
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.models.session_image import SessionImage
from app.models.session_board_history import SessionBoardHistory
from app.models.active_board_item import ActiveBoardItem
from app.schemas.session import SessionResponse, SessionCreate, SessionUpdate, ProjectDocumentResponse, LANGUAGE_BCP47_MAP
from app.schemas.session_transcript import SessionTranscriptResponse, PaginatedSessionTranscriptsResponse
from app.schemas.session_board_note import SessionBoardNoteResponse
from app.schemas.session_image_schema import SessionImageResponse, DeleteBatchImagesRequest, PaginatedSessionImagesResponse
from app.schemas.session_board_history_schema import (
    SessionBoardHistoryDiagramResponse,
    PaginatedSessionDiagramsResponse,
    PaginatedSessionSimulationsResponse,
    UpdateMediaStatusRequest,
    DeleteBatchDiagramsRequest,
    DeleteBatchSimulationsRequest,
)
from app.schemas.session_report_schema import SessionReportResponse
from app.common.enums import DiagramContentType, OrgUserRole, MediaItemStatus
from app.common.text_sanitizer import sanitize_ai_text
from app.shared.services.cloudflare_service import delete_file_from_r2
from app.shared.services.storage_cleanup_service import purge_session_storage_assets
from app.core.rate_limiter import limiter
from app.shared.services.country_service import get_db_curriculum_options
from app.models.project import Project

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/options")
@limiter.limit("30/minute")
async def get_session_options(
    request: Request,
    db: AsyncSession = Depends(get_db)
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
            {"value": "General", "label": "General (Non-academic)"}
        ] + [
            {"value": f"Grade {i}", "label": f"Grade {i}"}
            for i in range(1, 13)
        ] + [
            {"value": "University", "label": "University"},
            {"value": "Institute", "label": "Institute"}
        ],
        "curriculums": [
            {"value": c.code, "label": c.label}
            for c in curriculums
            if c.code.lower() not in {"il", "isr"}
            and "israel" not in c.label.lower()
            and "israel" not in getattr(c, "name", "").lower()
        ],
    }

@router.get("/", response_model=List[SessionResponse], status_code=status.HTTP_200_OK)
async def get_user_sessions(
    page: Optional[int] = Query(None, ge=1),
    page_size: Optional[int] = Query(None, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(Session).filter(Session.user_id == current_user.id).order_by(Session.created_at.desc())
    if page is not None:
        actual_page_size = page_size if page_size is not None else 20
        offset = (page - 1) * actual_page_size
        query = query.offset(offset).limit(actual_page_size)
    result = await db.execute(query)
    sessions = result.scalars().all()
    return list(sessions)

@router.post("/", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def create_session(
    session_data: SessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    from app.shared.services.token_budget_service import token_budget_service
    is_allowed, used, budget = await token_budget_service.check_budget(db, current_user.id)
    if not is_allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Daily token limit reached ({used:,}/{budget:,} tokens used today). You cannot create or enter sessions until tomorrow."
        )

    from app.shared.services.pricing_service import calculate_session_credits
    required_credits = calculate_session_credits(session_data.max_time_minutes)

    user_stmt = select(User).where(User.id == current_user.id).with_for_update().execution_options(populate_existing=True)
    user_res = await db.execute(user_stmt)
    user = user_res.scalars().first()
    if not user:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="User not found")

    if user.role != OrgUserRole.SUPER_ADMIN and user.credits < required_credits:
        raise HTTPException(
            status_code=status.HTTP_402_PAYMENT_REQUIRED,
            detail=f"Insufficient credits. Starting a {session_data.max_time_minutes}-minute session requires {required_credits} credits (1 credit/min), but your balance is {user.credits} credits. Please top up your balance.",
        )

    if user.credits >= required_credits:
        user.credits -= required_credits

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
    query = select(Session)
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        from app.shared.services.token_budget_service import token_budget_service
        is_allowed, used, budget = await token_budget_service.check_budget(db, current_user.id)
        if not is_allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily token limit reached ({used:,}/{budget:,} tokens used today). You cannot create or enter sessions until tomorrow."
            )
        query = query.filter(Session.id == session_id, Session.user_id == current_user.id)
    else:
        query = query.filter(Session.id == session_id)

    result = await db.execute(query)
    db_session = result.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    return db_session

@router.patch("/{session_id}", response_model=SessionResponse, status_code=status.HTTP_200_OK)
@limiter.limit("120/minute")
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
        if session_data.time_consumed_minutes > db_session.time_consumed_minutes:
            db_session.time_consumed_minutes = min(
                float(session_data.time_consumed_minutes),
                float(db_session.max_time_minutes) if db_session.max_time_minutes else float(session_data.time_consumed_minutes)
            )
        
    await db.commit()
    await db.refresh(db_session)
    return db_session

@router.get("/{session_id}/report", response_model=SessionReportResponse)
async def get_session_report(
    session_id: str,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid session_id format")

    result = await db.execute(select(Session).filter(Session.id == session_uuid))
    db_session = result.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    if db_session.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized")

    from app.models.session_report import SessionReport
    res_report = await db.execute(select(SessionReport).filter(SessionReport.session_id == session_uuid))
    report = res_report.scalars().first()
    
    if not report:
        raise HTTPException(status_code=404, detail="Report not generated yet")
        
    return report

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
        
    query = select(SessionTranscript).filter(
        SessionTranscript.session_id == db_session.id,
        ~SessionTranscript.text.like("[SESSION_%"),
        ~SessionTranscript.text.like("[SYSTEM_%"),
        ~SessionTranscript.text.like("[SYSTEM:%"),
        ~SessionTranscript.text.like("[System:%"),
        ~SessionTranscript.text.like("*[System:%"),
        ~SessionTranscript.text.like("[IDLE_PING%"),
        ~SessionTranscript.text.like("[USER_INTERRUPT%"),
        ~SessionTranscript.text.like("[THINKING%"),
        ~SessionTranscript.text.like("[THOUGHT%"),
        ~SessionTranscript.text.like("<think%"),
        ~SessionTranscript.text.like("<thought%"),
    )
    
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
        cleaned_items = []
        for item in items:
            clean_text = sanitize_ai_text(item.text) if item.sender == 'ai' else item.text
            if clean_text:
                item.text = clean_text
                cleaned_items.append(item)
        return PaginatedSessionTranscriptsResponse(
            items=cleaned_items,
            total=total,
            page=page,
            page_size=actual_page_size
        )
        
    result_items = await db.execute(query)
    cleaned_items = []
    for item in result_items.scalars().all():
        clean_text = sanitize_ai_text(item.text) if item.sender == 'ai' else item.text
        if clean_text:
            item.text = clean_text
            cleaned_items.append(item)
    return cleaned_items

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
        
    result_transcripts = await db.execute(
        select(SessionTranscript)
        .filter(
            SessionTranscript.session_id == db_session.id,
            ~SessionTranscript.text.like("[SESSION_%"),
            ~SessionTranscript.text.like("[SYSTEM_%"),
            ~SessionTranscript.text.like("[SYSTEM:%"),
            ~SessionTranscript.text.like("[System:%"),
            ~SessionTranscript.text.like("*[System:%"),
            ~SessionTranscript.text.like("[IDLE_PING%"),
            ~SessionTranscript.text.like("[USER_INTERRUPT%"),
            ~SessionTranscript.text.like("[THINKING%"),
            ~SessionTranscript.text.like("[THOUGHT%"),
            ~SessionTranscript.text.like("<think%"),
            ~SessionTranscript.text.like("<thought%"),
        )
        .order_by(SessionTranscript.created_at.asc())
    )
    transcripts = result_transcripts.scalars().all()
    
    def clean_transcript_text(raw: Optional[str]) -> str:
        return sanitize_ai_text(raw)

    def strip_markdown(text: str) -> str:
        s = re.sub(r'\*\*(.*?)\*\*', r'\1', text)
        s = re.sub(r'\*(.*?)\*', r'\1', s)
        s = re.sub(r'__(.*?)__', r'\1', s)
        s = re.sub(r'_(.*?)_', r'\1', s)
        s = re.sub(r'`{1,3}(.*?)`{1,3}', r'\1', s)
        s = re.sub(r'^#+\s+', '', s, flags=re.MULTILINE)
        return s.strip()

    clean_transcripts = []
    for t in transcripts:
        c_text = clean_transcript_text(t.text)
        if c_text:
            clean_transcripts.append((t, c_text))

    if not clean_transcripts:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No transcript records available to export"
        )

    session_name_safe = re.sub(r'[^a-zA-Z0-9_-]', '_', db_session.name or "session").strip('_') or 'session'

    if format == "json":
        import json
        data = [
            {
                "id": str(t.id),
                "speaker": "Student" if str(t.sender) == "user" else "AI Tutor",
                "sender": str(t.sender),
                "text": strip_markdown(c_text),
                "created_at": t.created_at.isoformat()
            }
            for t, c_text in clean_transcripts
        ]
        content = json.dumps(data, indent=2)
        filename = f"transcript_{session_name_safe}.json"
        media_type = "application/json"
    elif format == "md":
        content = f"# Transcript: {db_session.name}\n\n"
        content += f"_Generated on: {datetime.now(timezone.utc).strftime('%B %d, %Y')}_\n\n"
        content += "---\n\n"
        for t, c_text in clean_transcripts:
            sender_name = "Student" if str(t.sender) == "user" else "AI Tutor"
            time_str = t.created_at.strftime("%I:%M %p")
            content += f"### **{sender_name}** _({time_str})_\n\n"
            content += f"{c_text}\n\n"
        filename = f"transcript_{session_name_safe}.md"
        media_type = "text/markdown"
    else:
        content = f"Transcript for Session: {db_session.name}\n"
        content += f"Date: {datetime.now(timezone.utc).strftime('%B %d, %Y')}\n"
        content += "========================================\n\n"
        for t, c_text in clean_transcripts:
            sender_name = "Student" if str(t.sender) == "user" else "AI Tutor"
            time_str = t.created_at.strftime("%I:%M %p")
            content += f"[{time_str}] {sender_name}:\n{strip_markdown(c_text)}\n\n"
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
@limiter.limit("30/minute")
async def get_session_documents(
    request: Request,
    session_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    try:
        session_uuid = UUID(session_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Invalid session ID format")

    result_session = await db.execute(select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id))
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")
    # Fetch Project to get documents (lazy loading won't work in async without specific configuration)
    if not db_session.project_id:
        return []
    result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == db_session.project_id).order_by(ProjectDocument.filename.asc()))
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
    
    # Purge all AI-generated images for this session from Cloudflare R2 before DB deletion
    await purge_session_storage_assets(db, db_session.id)

    await db.delete(db_session)
    await db.commit()
    return


@router.get("/{session_id}/media/images", response_model=PaginatedSessionImagesResponse, status_code=status.HTTP_200_OK)
@limiter.limit("25/minute")
async def get_session_media_images(
    request: Request,
    session_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(12, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(
        select(Session).filter(Session.id == session_id, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    image_filters = [
        SessionImage.session_id == db_session.id,
        SessionImage.status.in_([MediaItemStatus.SUCCESS.value, MediaItemStatus.WORKING.value])
    ]
    count_query = select(func.count()).select_from(SessionImage).filter(*image_filters)
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * page_size
    result_images = await db.execute(
        select(SessionImage)
        .filter(*image_filters)
        .order_by(SessionImage.created_at.asc())
        .offset(offset)
        .limit(page_size)
    )
    items = list(result_images.scalars().all())

    has_more = (page * page_size) < total

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": has_more
    }


@router.delete("/{session_id}/media/images/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("15/minute")
async def delete_session_media_image(
    request: Request,
    session_id: str,
    image_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(
        select(Session).filter(Session.id == session_id, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    import uuid
    try:
        img_uuid = uuid.UUID(image_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid image_id format")

    result_img = await db.execute(
        select(SessionImage).filter(
            SessionImage.id == img_uuid,
            SessionImage.session_id == db_session.id
        )
    )
    img = result_img.scalars().first()
    if not img:
        raise HTTPException(status_code=404, detail="Image not found")

    try:
        await delete_file_from_r2(cast(str, img.image_url))
    except Exception as e:
        logger.error(f"Failed to delete image from R2: {e}")

    await db.delete(img)
    await db.commit()
    return


@router.post("/{session_id}/media/images/delete-batch", status_code=status.HTTP_200_OK)
@limiter.limit("10/minute")
async def delete_batch_session_media_images(
    request: Request,
    session_id: str,
    payload: DeleteBatchImagesRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(
        select(Session).filter(Session.id == session_id, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not payload.image_ids:
        return {"deleted_count": 0}

    result_images = await db.execute(
        select(SessionImage).filter(
            SessionImage.session_id == db_session.id,
            SessionImage.id.in_(payload.image_ids)
        )
    )
    images_to_delete = result_images.scalars().all()
    deleted_count = len(images_to_delete)

    for img in images_to_delete:
        try:
            await delete_file_from_r2(cast(str, img.image_url))
        except Exception:
            pass
        await db.delete(img)

    await db.commit()
    return {"deleted_count": deleted_count}


@router.get("/{session_id}/media/diagrams", response_model=PaginatedSessionDiagramsResponse, status_code=status.HTTP_200_OK)
@limiter.limit("25/minute")
async def get_session_media_diagrams(
    request: Request,
    session_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    content_type: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result_session = await db.execute(
        select(Session).filter(Session.id == session_id, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    diagram_types = [ct.value for ct in DiagramContentType]

    filters = [
        SessionBoardHistory.session_id == db_session.id,
        SessionBoardHistory.action == "add",
        SessionBoardHistory.status.in_([MediaItemStatus.SUCCESS.value, MediaItemStatus.WORKING.value])
    ]
    if content_type and content_type != 'all':
        if content_type == 'drawing_graph':
            filters.append(SessionBoardHistory.content_type.in_(['graph', 'diagram', 'drawing']))
        else:
            filters.append(SessionBoardHistory.content_type == content_type)
    else:
        filters.append(SessionBoardHistory.content_type.in_(diagram_types))

    count_query = select(func.count()).select_from(SessionBoardHistory).filter(*filters)
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * page_size
    result_diagrams = await db.execute(
        select(SessionBoardHistory)
        .filter(*filters)
        .order_by(SessionBoardHistory.created_at.asc())
        .offset(offset)
        .limit(page_size)
    )
    items = list(result_diagrams.scalars().all())

    has_more = (page * page_size) < total

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": has_more
    }


@router.delete("/{session_id}/media/diagrams/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("20/minute")
async def delete_session_media_diagram(
    request: Request,
    session_id: str,
    item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
        item_uuid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID format")

    result_session = await db.execute(
        select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    result_diagram = await db.execute(
        select(SessionBoardHistory).filter(
            SessionBoardHistory.id == item_uuid,
            SessionBoardHistory.session_id == db_session.id
        )
    )
    diagram = result_diagram.scalars().first()
    if not diagram:
        raise HTTPException(status_code=404, detail="Diagram not found")

    if diagram.item_id:
        try:
            active_uuid = uuid.UUID(diagram.item_id)
            await db.execute(
                delete(ActiveBoardItem).filter(
                    ActiveBoardItem.id == active_uuid,
                    ActiveBoardItem.session_id == db_session.id
                )
            )
        except ValueError:
            pass

    await db.delete(diagram)
    await db.commit()
    return


@router.post("/{session_id}/media/diagrams/delete-batch", status_code=status.HTTP_200_OK)
@limiter.limit("10/minute")
async def delete_batch_session_media_diagrams(
    request: Request,
    session_id: str,
    payload: DeleteBatchDiagramsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID format")

    result_session = await db.execute(
        select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not payload.diagram_ids:
        return {"deleted_count": 0}

    result_diagrams = await db.execute(
        select(SessionBoardHistory).filter(
            SessionBoardHistory.session_id == db_session.id,
            SessionBoardHistory.id.in_(payload.diagram_ids)
        )
    )
    diagrams_to_delete = result_diagrams.scalars().all()
    deleted_count = len(diagrams_to_delete)

    active_item_ids_to_clean: list[uuid.UUID] = []
    for diag in diagrams_to_delete:
        if diag.item_id:
            try:
                active_item_ids_to_clean.append(uuid.UUID(diag.item_id))
            except ValueError:
                pass
        await db.delete(diag)

    if active_item_ids_to_clean:
        await db.execute(
            delete(ActiveBoardItem).filter(
                ActiveBoardItem.id.in_(active_item_ids_to_clean),
                ActiveBoardItem.session_id == db_session.id
            )
        )

    await db.commit()
    return {"deleted_count": deleted_count}


@router.get("/{session_id}/media/simulations", response_model=PaginatedSessionSimulationsResponse, status_code=status.HTTP_200_OK)
@limiter.limit("25/minute")
async def get_session_media_simulations(
    request: Request,
    session_id: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(10, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid session ID format")

    result_session = await db.execute(
        select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    from app.agents.classroom_agent.services.html_simulation_service import promote_saved_html_simulations
    await promote_saved_html_simulations(db, session_id)

    filters = [
        SessionBoardHistory.session_id == db_session.id,
        SessionBoardHistory.content_type == "simulation",
        SessionBoardHistory.action == "add",
        SessionBoardHistory.status.in_([MediaItemStatus.SUCCESS.value, MediaItemStatus.WORKING.value, MediaItemStatus.FAILED.value])
    ]

    count_query = select(func.count()).select_from(SessionBoardHistory).filter(*filters)
    total_result = await db.execute(count_query)
    total = total_result.scalar() or 0

    offset = (page - 1) * page_size
    result_sims = await db.execute(
        select(SessionBoardHistory)
        .filter(*filters)
        .order_by(SessionBoardHistory.created_at.asc())
        .offset(offset)
        .limit(page_size)
    )
    items = list(result_sims.scalars().all())

    has_more = (page * page_size) < total

    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "has_more": has_more
    }


@router.delete("/{session_id}/media/simulations/{item_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("15/minute")
async def delete_session_media_simulation(
    request: Request,
    session_id: str,
    item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
        item_uuid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID format")

    result_session = await db.execute(
        select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    result_sim = await db.execute(
        select(SessionBoardHistory).filter(
            SessionBoardHistory.id == item_uuid,
            SessionBoardHistory.session_id == db_session.id
        )
    )
    sim = result_sim.scalars().first()
    if not sim:
        raise HTTPException(status_code=404, detail="Simulation not found")

    if sim.item_id:
        try:
            active_uuid = uuid.UUID(sim.item_id)
            await db.execute(
                delete(ActiveBoardItem).filter(
                    ActiveBoardItem.id == active_uuid,
                    ActiveBoardItem.session_id == db_session.id
                )
            )
        except ValueError:
            pass

    await db.delete(sim)
    await db.commit()
    return


@router.post("/{session_id}/media/simulations/delete-batch", status_code=status.HTTP_200_OK)
@limiter.limit("10/minute")
async def delete_batch_session_media_simulations(
    request: Request,
    session_id: str,
    payload: DeleteBatchSimulationsRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID format")

    result_session = await db.execute(
        select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    if not payload.simulation_ids:
        return {"deleted_count": 0}

    result_sims = await db.execute(
        select(SessionBoardHistory).filter(
            SessionBoardHistory.session_id == db_session.id,
            SessionBoardHistory.id.in_(payload.simulation_ids)
        )
    )
    sims_to_delete = result_sims.scalars().all()
    deleted_count = len(sims_to_delete)

    active_item_ids_to_clean: list[uuid.UUID] = []
    for sim in sims_to_delete:
        if sim.item_id:
            try:
                active_item_ids_to_clean.append(uuid.UUID(sim.item_id))
            except ValueError:
                pass
        await db.delete(sim)

    if active_item_ids_to_clean:
        await db.execute(
            delete(ActiveBoardItem).filter(
                ActiveBoardItem.id.in_(active_item_ids_to_clean),
                ActiveBoardItem.session_id == db_session.id
            )
        )

    await db.commit()
    return {"deleted_count": deleted_count}


@router.patch("/{session_id}/media/simulations/{item_id}/status", status_code=status.HTTP_200_OK)
@limiter.limit("30/minute")
async def update_simulation_status(
    request: Request,
    session_id: str,
    item_id: str,
    payload: UpdateMediaStatusRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
        item_uuid = uuid.UUID(item_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid UUID format")

    result_session = await db.execute(
        select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
    )
    db_session = result_session.scalars().first()
    if not db_session:
        raise HTTPException(status_code=404, detail="Session not found")

    result_sim = await db.execute(
        select(SessionBoardHistory).filter(
            or_(SessionBoardHistory.id == item_uuid, SessionBoardHistory.item_id == str(item_uuid)),
            SessionBoardHistory.session_id == db_session.id,
            SessionBoardHistory.content_type == "simulation",
            SessionBoardHistory.action == "add",
        ).order_by(SessionBoardHistory.created_at.desc()).limit(1)
    )
    sim = result_sim.scalars().first()
    if not sim:
        raise HTTPException(status_code=404, detail="Simulation not found")

    sim.status = payload.status
    await db.commit()
    return {"id": str(sim.id), "status": sim.status}



@router.post("/{session_id}/complete", status_code=status.HTTP_202_ACCEPTED)
async def complete_session(
    session_id: str,
    background_tasks: BackgroundTasks,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """
    Mark a session as completed (early exit) and trigger background report/persona generation.
    """
    import uuid
    try:
        session_uuid = uuid.UUID(session_id)
    except ValueError:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid session ID format")

    result = await db.execute(
        select(Session).filter(
            Session.id == session_uuid,
            Session.user_id == current_user.id
        )
    )
    session = result.scalars().first()
    if not session:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Session not found")

    from app.agents.classroom_agent.services.session_report_service import session_report_service
    from app.db.connection import SessionLocal as AsyncSessionLocal

    async def generate_report_bg():
        async with AsyncSessionLocal() as bg_db:
            await session_report_service.generate_session_report(bg_db, session_id)

    background_tasks.add_task(generate_report_bg)

    return {"status": "accepted", "message": "Session completion triggered in background"}
