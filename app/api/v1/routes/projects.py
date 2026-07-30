from typing import List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session as DBSession
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.project import Project
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument
from app.schemas.project import ProjectResponse, ProjectCreate, ProjectUpdate
from app.schemas.session import SessionResponse, SessionCreate, ProjectDocumentResponse

router = APIRouter()

@router.get("/", response_model=List[ProjectResponse])
def get_user_projects(
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    projects = db.query(Project).filter(Project.user_id == current_user.id).order_by(Project.created_at.desc()).all()
    return projects

@router.post("/", response_model=ProjectResponse, status_code=status.HTTP_201_CREATED)
def create_project(
    payload: ProjectCreate,
    db: DBSession = Depends(get_db),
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
        curriculum=payload.curriculum
    )
    db.add(project)
    db.commit()
    db.refresh(project)

    # Link standalone documents if provided
    if payload.document_ids:
        db.query(ProjectDocument).filter(
            ProjectDocument.id.in_(payload.document_ids),
            ProjectDocument.user_id == current_user.id
        ).update({ProjectDocument.project_id: project.id}, synchronize_session=False)
        db.commit()
        db.refresh(project)

    return project

@router.get("/{project_id}", response_model=ProjectResponse)
def get_project(
    project_id: UUID,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = db.query(Project).filter(Project.id == project_id, Project.user_id == current_user.id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    return project

@router.patch("/{project_id}", response_model=ProjectResponse)
def update_project(
    project_id: UUID,
    payload: ProjectUpdate,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = db.query(Project).filter(Project.id == project_id, Project.user_id == current_user.id).first()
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
        
    db.commit()
    db.refresh(project)
    return project

@router.delete("/{project_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(
    project_id: UUID,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = db.query(Project).filter(Project.id == project_id, Project.user_id == current_user.id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    db.delete(project)
    db.commit()
    return

@router.post("/{project_id}/sessions", response_model=SessionResponse, status_code=status.HTTP_201_CREATED)
def create_project_session(
    project_id: UUID,
    payload: SessionCreate,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = db.query(Project).filter(Project.id == project_id, Project.user_id == current_user.id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    session_count = db.query(SessionModel).filter(SessionModel.project_id == project.id).count()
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
        learning_goal=payload.learning_goal,
        custom_prompt=payload.custom_prompt
    )
    db.add(session)
    db.commit()
    db.refresh(session)
    return session

@router.get("/{project_id}/sessions", response_model=List[SessionResponse])
def get_project_sessions(
    project_id: UUID,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = db.query(Project).filter(Project.id == project_id, Project.user_id == current_user.id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    sessions = db.query(SessionModel).filter(SessionModel.project_id == project.id).order_by(SessionModel.created_at.desc()).all()
    return sessions

@router.get("/{project_id}/documents", response_model=List[ProjectDocumentResponse])
def get_project_documents(
    project_id: UUID,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    project = db.query(Project).filter(Project.id == project_id, Project.user_id == current_user.id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")

    documents = db.query(ProjectDocument).filter(ProjectDocument.project_id == project.id).all()
    return documents
