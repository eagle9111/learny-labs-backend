import re
import uuid
import logging
from typing import Optional, Tuple
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from app.models.session import Session as SessionModel
from app.models.session_memory import SessionMemory
from app.models.project_document import ProjectDocument
from app.models.active_board_item import ActiveBoardItem
from app.models.session_board_history import SessionBoardHistory

logger = logging.getLogger(__name__)

PAGE_URL_REGEX = re.compile(r'/api/v1/documents/([a-f0-9\-]+)/pages/(\d+)', re.IGNORECASE)


class DocumentProgressService:
    """
    Tracks and recovers the active study document and current page across turns and sessions.
    Ensures the AI tutor never restarts from Page 1 when continuing a book or document.
    """

    async def get_active_document_and_page(
        self,
        db: AsyncSession,
        session_id: uuid.UUID
    ) -> Tuple[Optional[ProjectDocument], Optional[int]]:
        """
        Determines the current active document and page number for a given session.
        Inspection hierarchy:
        1. Visible ActiveBoardItem with a document page image.
        2. SessionMemory (current_document_id, current_page).
        3. Most recent SessionBoardHistory record with a document page.
        4. Project documents last_page_read.
        """
        try:
            # 1. Check visible active board item
            res_board = await db.execute(
                select(ActiveBoardItem).filter(
                    ActiveBoardItem.session_id == session_id,
                    ActiveBoardItem.status == "visible"
                ).order_by(ActiveBoardItem.created_at.desc())
            )
            for item in res_board.scalars().all():
                match = PAGE_URL_REGEX.search(str(item.content))
                if match:
                    doc_uuid = uuid.UUID(match.group(1))
                    page_num = int(match.group(2))
                    doc = await db.get(ProjectDocument, doc_uuid)
                    return doc, page_num

            # 2. Check SessionMemory
            res_mem = await db.execute(
                select(SessionMemory).filter(SessionMemory.session_id == session_id)
            )
            mem = res_mem.scalars().first()
            if mem and mem.current_document_id and mem.current_page:
                doc = await db.get(ProjectDocument, mem.current_document_id)
                return doc, mem.current_page

            # 3. Check SessionBoardHistory for this session
            res_hist = await db.execute(
                select(SessionBoardHistory).filter(
                    SessionBoardHistory.session_id == session_id,
                    SessionBoardHistory.content.ilike("%/pages/%")
                ).order_by(SessionBoardHistory.created_at.desc()).limit(5)
            )
            for hist in res_hist.scalars().all():
                match = PAGE_URL_REGEX.search(str(hist.content))
                if match:
                    doc_uuid = uuid.UUID(match.group(1))
                    page_num = int(match.group(2))
                    doc = await db.get(ProjectDocument, doc_uuid)
                    return doc, page_num

            # 4. Check project-level documents
            res_sess = await db.execute(select(SessionModel).filter(SessionModel.id == session_id))
            sess = res_sess.scalars().first()
            if sess and sess.project_id:
                res_docs = await db.execute(
                    select(ProjectDocument).filter(ProjectDocument.project_id == sess.project_id)
                )
                docs = res_docs.scalars().all()
                if len(docs) == 1:
                    d = docs[0]
                    return d, (d.last_page_read or 1)
                for d in docs:
                    if d.last_page_read and d.last_page_read > 1:
                        return d, d.last_page_read
                # When multiple documents exist in project and none opened yet, return None
                return None, None

        except Exception as e:
            logger.error(f"[DocumentProgressService] Error fetching active document/page: {e}")

        return None, None

    async def record_active_document_page(
        self,
        db: AsyncSession,
        session_id: uuid.UUID,
        document_id: uuid.UUID | str,
        page: int
    ) -> None:
        """
        Persists the current active document and page number to SessionMemory and ProjectDocument.
        """
        if not page or page < 1:
            return

        try:
            doc_uuid = uuid.UUID(str(document_id))
            # Update ProjectDocument
            doc = await db.get(ProjectDocument, doc_uuid)
            if doc:
                doc.last_page_read = page

            # Update SessionMemory
            res_mem = await db.execute(
                select(SessionMemory).filter(SessionMemory.session_id == session_id)
            )
            mem = res_mem.scalars().first()
            if mem:
                mem.current_document_id = doc_uuid
                mem.current_page = page
            else:
                new_mem = SessionMemory(
                    session_id=session_id,
                    current_document_id=doc_uuid,
                    current_page=page,
                    topics_mastered="None",
                    topics_pending="",
                    summary=f"Studying document page {page}."
                )
                db.add(new_mem)

            await db.commit()
            logger.info(f"📌 [DocumentProgressService] Saved active document={document_id} page={page} for session={session_id}")
        except Exception as e:
            await db.rollback()
            logger.error(f"[DocumentProgressService] Failed to record active page: {e}")


document_progress_service = DocumentProgressService()
