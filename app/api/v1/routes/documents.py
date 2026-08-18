import logging
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, status, Request
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import cast, Optional
from uuid import UUID
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.project_document import ProjectDocument
from app.schemas.session import ProjectDocumentResponse
from app.shared.services.cloudflare_service import upload_file_to_r2, delete_file_from_r2
from app.core.file_validation import validate_upload_file, validate_document_length, MAX_TOTAL_SIZE_BYTES
from app.core.rate_limiter import limiter
from app.models.project import Project

router = APIRouter()
logger = logging.getLogger(__name__)

@router.post("/", response_model=ProjectDocumentResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
async def upload_document(
    request: Request,
    project_id: Optional[UUID] = Form(None),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if project_id:
        result = await db.execute(select(Project).filter(Project.id == project_id, Project.user_id == current_user.id))
        db_project = result.scalars().first()
        if not db_project:
            raise HTTPException(status_code=404, detail="Project not found or not owned by user")

    if file.size:
        file_size = file.size
    else:
        file.file.seek(0, 2)
        file_size = file.file.tell()
        file.file.seek(0)
        
    content_type = file.content_type or "application/octet-stream"
    
    if file_size > MAX_TOTAL_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="File too large.")

    file_bytes = await file.read()
    await file.seek(0)

    # Full validation: content-type, filename security (double extensions, dangerous types),
    # extension↔content-type cross-check, and magic byte signature verification
    validate_upload_file(content_type, file_size, file.filename, file_bytes=file_bytes)

    validate_document_length(file_bytes, content_type, file.filename)

    try:
        folder_name = str(project_id) if project_id else f"standalone/{current_user.id}"
        r2_result = upload_file_to_r2(file, folder_name)
        
        doc = ProjectDocument(
            user_id=current_user.id,
            project_id=project_id,
            filename=r2_result.get("filename", file.filename),
            file_path=r2_result.get("secure_url"),
            size_bytes=r2_result.get("bytes", file_size)
        )
        db.add(doc)
        await db.commit()
        await db.refresh(doc)
        
        return doc
    except Exception as e:
        import traceback
        logger.error(f"[DocumentUpload] Failed to upload document: {e}\n{traceback.format_exc()}")
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to upload document. Please try again."
        )

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
async def delete_document(
    request: Request,
    document_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    result = await db.execute(select(ProjectDocument).filter(
        ProjectDocument.id == document_id,
        ProjectDocument.user_id == current_user.id
    ))
    doc = result.scalars().first()
    
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    try:
        # Delete from Cloudflare R2
        delete_file_from_r2(cast(str, doc.file_path))
        
        # Delete from DB
        await db.delete(doc)
        await db.commit()
    except Exception as e:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete document: {str(e)}"
        )
