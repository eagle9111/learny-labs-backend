import logging
from typing import List, Optional
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status, Query, Request
from app.core.rate_limiter import limiter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update, delete
from sqlalchemy.orm import selectinload
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.project import Project
from app.models.session import Session as SessionModel, TutorLanguage
from app.models.project_document import ProjectDocument
from app.common.enums import OrgUserRole
from app.schemas.project import ProjectResponse, ProjectCreate, ProjectUpdate
from app.shared.services.cloudflare_service import delete_file_from_r2
from app.shared.services.cache_service import cache_service
from typing import cast

router = APIRouter()
logger = logging.getLogger(__name__)

@router.get("/", response_model=List[ProjectResponse])
@limiter.limit("60/minute")
async def get_user_projects(
    request: Request,
    page: Optional[int] = Query(None, ge=1),
    page_size: Optional[int] = Query(None, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = (
        select(Project)
        .options(selectinload(Project.sessions))
        .filter(Project.user_id == current_user.id)
        .order_by(Project.created_at.desc())
    )
    if page is not None:
        actual_page_size = page_size or 20
        offset = (page - 1) * actual_page_size
        query = query.offset(offset).limit(actual_page_size)
    result = await db.execute(query)
    return list(result.scalars().all())

@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def create_project(
    request: Request,
    payload: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    voice_defaults = {
        TutorLanguage.ENGLISH: "en_US-kusal-medium",
        TutorLanguage.SPANISH: "es_ES-carlfm-x_low",
        TutorLanguage.FRENCH: "fr_FR-gilles-low",
        TutorLanguage.GERMAN: "de_DE-thorsten-medium",
        TutorLanguage.ARABIC: "ar-SA-HamedNeural",
    }
    tutor_voice = payload.tutor_voice
    if not tutor_voice or tutor_voice in ("MALE", "FEMALE", "en_us_male"):
        tutor_voice = voice_defaults.get(payload.language, "en_US-kusal-medium")

    project = Project(
        user_id=current_user.id,
        name=payload.name,
        prior_knowledge=payload.prior_knowledge,
        language=payload.language,
        tutor_persona=payload.tutor_persona,
        subject=payload.subject,
        grade_level=payload.grade_level,
        curriculum=payload.curriculum,
        tutor_voice=tutor_voice,
        ping_timeout_seconds=payload.ping_timeout_seconds,
        session_timeout_seconds=payload.session_timeout_seconds
    )
    db.add(project)
    await db.commit()
    await db.refresh(project)

    # Link standalone documents if provided
    if payload.document_ids:
        await db.execute(
            update(ProjectDocument)
            .where(ProjectDocument.id.in_(payload.document_ids))
            .where(ProjectDocument.user_id == current_user.id)
            .values(project_id=project.id)
        )
        await db.commit()
        await db.refresh(project)

    # Reload project to get relationships
    result = await db.execute(
        select(Project)
        .options(selectinload(Project.sessions))
        .filter(Project.id == project.id)
    )
    return result.scalars().first()

@router.get("/{project_id}", response_model=ProjectResponse)
@limiter.limit("60/minute")
async def get_project(
    request: Request,
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(Project).options(selectinload(Project.sessions))
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        query = query.filter(Project.id == project_id, Project.user_id == current_user.id)
    else:
        query = query.filter(Project.id == project_id)

    result = await db.execute(query)
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project

@router.patch("/{project_id}", response_model=ProjectResponse)
@limiter.limit("20/minute")
async def update_project(
    request: Request,
    project_id: UUID,
    payload: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(Project).options(selectinload(Project.sessions))
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        query = query.filter(Project.id == project_id, Project.user_id == current_user.id)
    else:
        query = query.filter(Project.id == project_id)

    result = await db.execute(query)
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    if payload.name is not None:
        project.name = payload.name
    if payload.prior_knowledge is not None:
        project.prior_knowledge = payload.prior_knowledge
    if payload.language is not None:
        project.language = payload.language
    if payload.tutor_persona is not None:
        project.tutor_persona = payload.tutor_persona
    if payload.subject is not None:
        project.subject = payload.subject
    if payload.grade_level is not None:
        project.grade_level = payload.grade_level
    if payload.curriculum is not None:
        project.curriculum = payload.curriculum
    if payload.tutor_voice is not None:
        project.tutor_voice = payload.tutor_voice
    
    target_ping = payload.ping_timeout_seconds if payload.ping_timeout_seconds is not None else project.ping_timeout_seconds
    target_session = payload.session_timeout_seconds if payload.session_timeout_seconds is not None else project.session_timeout_seconds
    if target_session <= target_ping:
        raise HTTPException(
            status_code=400,
            detail=f"Session timeout ({target_session}s) must be greater than ping timeout ({target_ping}s)"
        )

    if payload.ping_timeout_seconds is not None:
        project.ping_timeout_seconds = payload.ping_timeout_seconds
    if payload.session_timeout_seconds is not None:
        project.session_timeout_seconds = payload.session_timeout_seconds
        
    await db.commit()
    await db.refresh(project)
    return project

@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def delete_project(
    request: Request,
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    query = select(Project)
    if current_user.role != OrgUserRole.SUPER_ADMIN:
        query = query.filter(Project.id == project_id, Project.user_id == current_user.id)
    else:
        query = query.filter(Project.id == project_id)

    result = await db.execute(query)
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    # 1. Get all session IDs for this project
    result_sessions = await db.execute(select(SessionModel.id).where(SessionModel.project_id == project_id))
    session_ids = result_sessions.scalars().all()
    
    if session_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot delete this project because it still has active sessions. Please delete all sessions first."
        )
        
    # 2. Delete the project documents from Cloudflare R2
    result_docs = await db.execute(select(ProjectDocument).where(ProjectDocument.project_id == project_id))
    docs = result_docs.scalars().all()
    for doc in docs:
        if doc.file_path:
            try:
                await delete_file_from_r2(cast(str, doc.file_path))
                await cache_service.delete_document(cast(str, doc.file_path))
            except Exception as e:
                logger.error(f"[ProjectDelete] Failed to delete document {doc.id} from R2/cache: {e}")

    # 3. Delete the project documents from DB
    await db.execute(delete(ProjectDocument).where(ProjectDocument.project_id == project_id))

    # 4. Delete the project
    await db.delete(project)
    await db.commit()
    return
