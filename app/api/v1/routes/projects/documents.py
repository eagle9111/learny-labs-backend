from typing import List
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request
from app.core.rate_limiter import limiter
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.project import Project
from app.models.project_document import ProjectDocument
from app.common.enums import OrgUserRole
from app.schemas.session import ProjectDocumentResponse

router = APIRouter()

@router.get("/{project_id}/documents", response_model=List[ProjectDocumentResponse])
@limiter.limit("30/minute")
async def get_project_documents(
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

    result_docs = await db.execute(select(ProjectDocument).filter(ProjectDocument.project_id == project.id))
    return list(result_docs.scalars().all())
