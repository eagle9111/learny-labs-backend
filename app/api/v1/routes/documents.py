import os
import asyncio
import logging
import time
import httpx
from fastapi import APIRouter, Depends, UploadFile, File, Form, HTTPException, status, Request, Response
from sqlalchemy import func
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
from app.core.file_validation import (
    validate_upload_file,
    validate_document_length,
    MAX_TOTAL_SIZE_BYTES,
    MAX_PROJECT_DOCUMENTS,
)
from app.core.rate_limiter import limiter
from app.models.project import Project
from app.models.session import Session
from app.shared.services.cache_service import cache_service

from app.core.url_validator import validate_safe_storage_url

router = APIRouter()
logger = logging.getLogger(__name__)

async def _fetch_cached_doc_bytes(url: str) -> bytes:
    safe_url = validate_safe_storage_url(url)
    cached = await cache_service.get_document(safe_url)
    if cached:
        return cached

    doc_bytes: bytes | None = None
    try:
        async with httpx.AsyncClient(timeout=10.0) as http_client:
            resp = await http_client.get(safe_url)
            resp.raise_for_status()
            doc_bytes = resp.content
    except Exception as http_err:
        logger.warning(
            f"[_fetch_cached_doc_bytes] Public HTTP fetch failed for {safe_url}: {http_err}. "
            "Falling back to direct Cloudflare R2 S3 download."
        )
        from app.shared.services.cloudflare_service import download_file_from_r2
        doc_bytes = await download_file_from_r2(url)

    if doc_bytes:
        await cache_service.set_document(safe_url, doc_bytes, ttl_seconds=300)
    return doc_bytes

def _render_pdf_page_sync(doc_bytes: bytes, page_number: int) -> bytes:
    import pymupdf
    pdf_doc = pymupdf.open(stream=doc_bytes, filetype="pdf")
    total_pages = len(pdf_doc)
    if total_pages == 0:
        raise ValueError("PDF document has 0 pages.")
    safe_page = min(total_pages, max(1, page_number))
    if safe_page != page_number:
        logger.warning(
            f"[DocumentPagePreview] Requested page {page_number} is out of range (1 - {total_pages}). "
            f"Clamping to page {safe_page}."
        )
    page = pdf_doc[safe_page - 1]
    pix = page.get_pixmap(dpi=150)
    return pix.tobytes("png")

@router.post("/", response_model=ProjectDocumentResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("20/minute")
async def upload_document(
    request: Request,
    project_id: Optional[UUID] = Form(None),
    session_id: Optional[str] = Form(None),
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    if not project_id and session_id:
        try:
            session_uuid = UUID(session_id)
            result_s = await db.execute(
                select(Session).filter(Session.id == session_uuid, Session.user_id == current_user.id)
            )
            db_session = result_s.scalars().first()
            if db_session and db_session.project_id:
                project_id = db_session.project_id
        except (ValueError, TypeError):
            pass

    if project_id:
        result = await db.execute(select(Project).filter(Project.id == project_id, Project.user_id == current_user.id))
        db_project = result.scalars().first()
        if not db_project:
            raise HTTPException(status_code=404, detail="Project not found or not owned by user")

        doc_count_res = await db.execute(
            select(func.count(ProjectDocument.id)).filter(
                ProjectDocument.project_id == project_id,
                ProjectDocument.user_id == current_user.id
            )
        )
        current_docs_count = doc_count_res.scalar() or 0
        if current_docs_count >= MAX_PROJECT_DOCUMENTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Project document limit reached. A project can hold at most {MAX_PROJECT_DOCUMENTS} documents. Please delete an existing document before uploading a new one."
            )
    else:
        doc_count_res = await db.execute(
            select(func.count(ProjectDocument.id)).filter(
                ProjectDocument.project_id.is_(None),
                ProjectDocument.user_id == current_user.id
            )
        )
        current_docs_count = doc_count_res.scalar() or 0
        if current_docs_count >= MAX_PROJECT_DOCUMENTS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Standalone document limit reached. You can hold at most {MAX_PROJECT_DOCUMENTS} documents. Please delete an existing document before uploading a new one."
            )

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
        r2_result = await upload_file_to_r2(file, folder_name)
        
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
        
        # Trigger asynchronous problem indexing so it is pre-warmed for the classroom agent
        try:
            import asyncio
            from app.shared.services.document_index_service import document_index_service
            from app.shared.services.cache_service import cache_service
            await cache_service.set_document(str(doc.file_path), file_bytes, ttl_seconds=1800)
            asyncio.create_task(document_index_service.index_document(doc))
            if str(doc.filename).lower().endswith('.pdf'):
                from app.shared.services.document_search_service import prewarm_document
                asyncio.create_task(prewarm_document(doc, file_bytes))
        except Exception as idx_err:
            logger.debug(f"[DocumentUpload] Pre-indexing trigger skipped: {idx_err}")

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
@limiter.limit("20/minute")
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
        await delete_file_from_r2(cast(str, doc.file_path))
        
        # Purge from Redis / in-memory cache
        await cache_service.delete_document(cast(str, doc.file_path))

        # Purge problem index cache
        try:
            from app.shared.services.document_index_service import document_index_service
            fp = document_index_service.get_document_fingerprint(doc)
            await cache_service.delete_problem_index(fp)
        except Exception:
            pass
        
        # Delete from DB
        await db.delete(doc)
        await db.commit()
    except Exception as e:
        await db.rollback()
        logger.error(f"Failed to delete document {document_id}: {e}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document. Please try again later."
        )

@router.get("/{document_id}/pages/{page_number}")
@limiter.limit("120/minute")
async def get_document_page_image(
    request: Request,
    document_id: str,
    page_number: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user)
):
    """Renders and streams a specific PDF page as a high-resolution PNG image."""
    clean_id = (document_id or "").strip()
    parsed_uuid: Optional[UUID] = None
    try:
        parsed_uuid = UUID(clean_id)
    except Exception:
        parsed_uuid = None

    doc: Optional[ProjectDocument] = None
    if parsed_uuid:
        result = await db.execute(select(ProjectDocument).filter(
            ProjectDocument.id == parsed_uuid,
            ProjectDocument.user_id == current_user.id
        ))
        doc = result.scalars().first()

    # Resilient fallback: auto-heal truncated/hallucinated UUIDs (e.g. LLM dropped a char)
    if not doc and len(clean_id) >= 8:
        from sqlalchemy import cast as sql_cast, String
        prefix = clean_id[:8]
        result = await db.execute(select(ProjectDocument).filter(
            ProjectDocument.user_id == current_user.id,
            sql_cast(ProjectDocument.id, String).ilike(f"{prefix}%")
        ))
        candidates = result.scalars().all()
        if len(candidates) == 1:
            doc = candidates[0]
            logger.info(f"[DocumentsAPI] Auto-healed document_id '{clean_id}' -> '{doc.id}'")
        elif len(candidates) > 1:
            # Pick the candidate sharing the longest common prefix
            doc = max(candidates, key=lambda c: len(os.path.commonprefix([str(c.id).lower(), clean_id.lower()])))
            logger.info(f"[DocumentsAPI] Auto-healed document_id '{clean_id}' -> '{doc.id}'")

    # Resilient fallback 2: match by file_path substring (e.g. R2 storage unique id)
    if not doc:
        bare_id = clean_id.replace('-', '')
        res_fp = await db.execute(select(ProjectDocument).filter(
            ProjectDocument.user_id == current_user.id,
            (ProjectDocument.file_path.ilike(f"%{clean_id}%") | ProjectDocument.file_path.ilike(f"%{bare_id}%"))
        ))
        doc = res_fp.scalars().first()
        if doc:
            logger.info(f"[DocumentsAPI] Matched document by storage path for '{clean_id}' -> '{doc.id}'")

    # Resilient fallback 3: match by filename
    if not doc:
        res_fn = await db.execute(select(ProjectDocument).filter(
            ProjectDocument.user_id == current_user.id,
            ProjectDocument.filename.ilike(f"%{clean_id}%")
        ))
        doc = res_fn.scalars().first()
        if doc:
            logger.info(f"[DocumentsAPI] Matched document by filename for '{clean_id}' -> '{doc.id}'")

    # Resilient fallback 4: user's most recent attached document
    if not doc:
        res_recent = await db.execute(select(ProjectDocument).filter(
            ProjectDocument.user_id == current_user.id
        ).order_by(ProjectDocument.id.desc()).limit(1))
        doc = res_recent.scalars().first()
        if doc:
            logger.info(f"[DocumentsAPI] Fallback to user's latest document for '{clean_id}' -> '{doc.id}'")

    if not doc:
        raise HTTPException(status_code=404, detail="Document not found or unauthorized")


    url = str(doc.file_path)
    try:
        doc_bytes = await _fetch_cached_doc_bytes(url)

        if url.lower().endswith('.pdf'):
            try:
                png_bytes = await asyncio.to_thread(_render_pdf_page_sync, doc_bytes, page_number)
            except ValueError as ve:
                raise HTTPException(status_code=400, detail=str(ve))

            return Response(
                content=png_bytes,
                media_type="image/png",
                headers={"Cache-Control": "public, max-age=86400"}
            )
        else:
            media_type = "image/png"
            if url.lower().endswith(('.jpg', '.jpeg')):
                media_type = "image/jpeg"
            elif url.lower().endswith('.webp'):
                media_type = "image/webp"
            return Response(
                content=doc_bytes,
                media_type=media_type,
                headers={"Cache-Control": "public, max-age=86400"}
            )
    except HTTPException:
        raise
    except Exception as err:
        logger.error(f"[DocumentPagePreview] Failed to render page {page_number} for {document_id}: {err}")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to render document page. Please try again later."
        )

