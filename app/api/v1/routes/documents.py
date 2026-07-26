from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, status, Request
from sqlalchemy.orm import Session as DBSession
from typing import cast, Optional
from uuid import UUID
from app.db.connection import get_db
from app.security.dependencies import get_current_user
from app.models.user import User
from app.models.session_document import SessionDocument
from app.schemas.session import SessionDocumentResponse
from app.services.core.cloudflare_service import upload_file_to_r2, delete_file_from_r2
from app.core.file_validation import validate_upload_file, MAX_TOTAL_SIZE_BYTES
from app.core.rate_limiter import limiter

router = APIRouter()

from app.models.session import Session

@router.post("/", response_model=SessionDocumentResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
def upload_document(
    request: Request,
    session_id: Optional[UUID] = Form(None),
    file: UploadFile = File(...),
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if session_id:
        db_session = db.query(Session).filter(Session.id == session_id, Session.user_id == current_user.id).first()
        if not db_session:
            raise HTTPException(status_code=404, detail="Session not found or not owned by user")

    if file.size:
        file_size = file.size
    else:
        file.file.seek(0, 2)
        file_size = file.file.tell()
        file.file.seek(0)
        
    validate_upload_file(file.content_type, file_size, file.filename)
    
    if file_size > MAX_TOTAL_SIZE_BYTES:
        raise HTTPException(status_code=413, detail="File too large.")

    try:
        folder_name = str(session_id) if session_id else f"standalone/{current_user.id}"
        r2_result = upload_file_to_r2(file, folder_name)
        
        doc = SessionDocument(
            user_id=current_user.id,
            session_id=session_id,
            filename=r2_result.get("filename", file.filename),
            file_path=r2_result.get("secure_url"),
            size_bytes=r2_result.get("bytes", file_size)
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)
        
        return doc
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        print("Upload Error:", tb)
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to upload document: {str(e)}\n{tb}"
        )

@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
@limiter.limit("10/minute")
def delete_document(
    request: Request,
    document_id: UUID,
    db: DBSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    doc = db.query(SessionDocument).filter(
        SessionDocument.id == document_id,
        SessionDocument.user_id == current_user.id
    ).first()
    
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found")
        
    try:
        # Delete from Cloudflare R2
        delete_file_from_r2(cast(str, doc.file_path))
        
        # Delete from DB
        db.delete(doc)
        db.commit()
    except Exception as e:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Failed to delete document: {str(e)}"
        )
