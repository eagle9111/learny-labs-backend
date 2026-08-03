from typing import List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import update, func, delete
from sqlalchemy.orm import selectinload
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.project import Project
from app.models.session import Session as SessionModel, TokenManagementLevel
from app.models.project_document import ProjectDocument
from app.schemas.project import ProjectResponse, ProjectCreate, ProjectUpdate
from app.schemas.session import SessionResponse, SessionCreate, ProjectDocumentResponse

router = APIRouter()

@router.get("/", response_model=List[ProjectResponse])
async def get_user_projects(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(
        select(Project)
        .options(selectinload(Project.sessions))
        .filter(Project.user_id == current_user.id)
        .order_by(Project.created_at.desc())
    )
    return list(result.scalars().all())

@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
async def create_project(
    payload: ProjectCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = Project(
        user_id=current_user.id,
        name=payload.name,
        prior_knowledge=payload.prior_knowledge,
        language=payload.language,
        tutor_persona=payload.tutor_persona,
        subject=payload.subject,
        grade_level=payload.grade_level,
        curriculum=payload.curriculum,
        tutor_voice=payload.tutor_voice,
        max_tokens_level=payload.max_tokens_level or TokenManagementLevel.MEDIUM,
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
async def get_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(
        select(Project)
        .options(selectinload(Project.sessions))
        .filter(Project.id == project_id, Project.user_id == current_user.id)
    )
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project

@router.patch("/{project_id}", response_model=ProjectResponse)
async def update_project(
    project_id: UUID,
    payload: ProjectUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(
        select(Project)
        .options(selectinload(Project.sessions))
        .filter(Project.id == project_id, Project.user_id == current_user.id)
    )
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
    if payload.max_tokens_level is not None:
        project.max_tokens_level = payload.max_tokens_level
    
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
async def delete_project(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Project).filter(Project.id == project_id, Project.user_id == current_user.id))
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
        
    # 2. Delete the project documents (if any)
    await db.execute(delete(ProjectDocument).where(ProjectDocument.project_id == project_id))

    # 3. Delete the project
    await db.delete(project)
    await db.commit()
    return

@router.post("/{project_id}/sessions", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
async def create_project_session(
    project_id: UUID,
    payload: SessionCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Project).filter(Project.id == project_id, Project.user_id == current_user.id))
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    result_count = await db.execute(select(func.count(SessionModel.id)).filter(SessionModel.project_id == project.id))
    session_count = result_count.scalar() or 0
    if session_count >= 10:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A project can have at most 10 sessions"
        )

    session = SessionModel(
        user_id=current_user.id,
        project_id=project.id,
        name=payload.name,
        max_time_minutes=payload.max_time_minutes,
        learning_goal=payload.learning_goal
    )
    db.add(session)
    await db.commit()
    await db.refresh(session)
    return session

@router.get("/{project_id}/sessions", response_model=List[SessionResponse])
async def get_project_sessions(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Project).filter(Project.id == project_id, Project.user_id == current_user.id))
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    result_sessions = await db.execute(select(SessionModel).filter(SessionModel.project_id == project.id).order_by(SessionModel.created_at.desc()))
    return list(result_sessions.scalars().all())

@router.get("/{project_id}/documents", response_model=List[ProjectDocumentResponse])
async def get_project_documents(
    project_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(Project).filter(Project.id == project_id, Project.user_id == current_user.id))
    project = result.scalars().first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == project.id))
    return list(result_docs.scalars().all())
