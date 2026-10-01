from typing import Optional, Sequence, Tuple
import uuid
import re
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload
from app.models.session import Session as SessionModel
from app.models.project_document import ProjectDocument

class ContextPipelineService:
    async def get_document_context(self, db: AsyncSession | None, session_id: str) -> str:
        if not db or not session_id:
            return ""
        try:
            s_uuid = uuid.UUID(session_id)
            res = await db.execute(
                select(SessionModel)
                .options(joinedload(SessionModel.board_notes))
                .filter(SessionModel.id == s_uuid)
            )
            session = res.scalars().first()
            if session:
                documents = []
                if session.project_id:
                    res_docs = await db.execute(
                        select(ProjectDocument).filter(ProjectDocument.project_id == session.project_id)
                    )
                    documents = res_docs.scalars().all()
                if not documents:
                    res_docs = await db.execute(
                        select(ProjectDocument).filter(ProjectDocument.user_id == session.user_id).limit(10)
                    )
                    documents = res_docs.scalars().all()

                from app.shared.services.document_progress_service import document_progress_service
                active_doc, active_page = await document_progress_service.get_active_document_and_page(db, s_uuid)

                board_history, docs_section = self.build_context_prompt(
                    session, documents=documents, active_doc=active_doc, active_page=active_page
                )
                
                parts = []
                if board_history.strip():
                    parts.append(board_history.strip())
                if docs_section.strip():
                    parts.append(docs_section.strip())
                    
                return "\n\n".join(parts)
            return ""
        except Exception:
            return ""

    @staticmethod
    def build_context_prompt(
        session: SessionModel,
        documents: Optional[Sequence] = None,
        active_doc: Optional[ProjectDocument] = None,
        active_page: Optional[int] = None
    ) -> Tuple[str, str]:
        """
        Formats board history and attached document context.
        Returns: (board_history_prompt, documents_prompt)
        """
        board_history = ""
        if hasattr(session, 'board_notes') and session.board_notes:
            notes_list = [f"Note #{n.note_index}: {n.content}" for n in session.board_notes[-5:]]
            board_history = "\nPREVIOUS BOARD NOTES:\n" + "\n".join(notes_list)

        docs_section = ""
        if documents and len(documents) > 0:
            doc_info = []
            for d in documents:
                fname = getattr(d, 'filename', 'Attachment')
                d_id = getattr(d, 'id', '')
                
                # Check for explicit page range in filename (e.g., "..._40_pages-1-20.pdf")
                range_match = re.search(r'pages?[-_ ]*(\d+)[-_ ]*(\d+)', fname, re.IGNORECASE)
                if range_match:
                    p_start, p_end = range_match.group(1), range_match.group(2)
                    doc_info.append(
                        f"- Document: '{fname}' (ID: {d_id})\n"
                        f"  * Available Page Range: Page {p_start} to Page {p_end} (Total {p_end} pages).\n"
                        f"  * CRITICAL: Do NOT attempt to display or read pages beyond Page {p_end}. The final page of this document is Page {p_end}.\n"
                        f"  * Page Images: /api/v1/documents/{d_id}/pages/{{page_num}}"
                    )
                else:
                    doc_info.append(f"- Document: '{fname}' (ID: {d_id}) | Page Images: /api/v1/documents/{d_id}/pages/{{page_num}}")
            
            docs_list_str = "\n".join(doc_info)
            docs_section = (
                f"\nATTACHED DOCUMENTS:\n{docs_list_str}\n"
                f"Call `read_project_document(document_id)` to examine specific pages, exercises, or formulas when the student refers to their materials. "
                f"Always verify page numbers against the available page count before displaying them on the board."
            )

            if active_doc and active_page:
                progress_prompt = (
                    f"\nACTIVE STUDY PROGRESS:\n"
                    f"- Current Active Document: '{active_doc.filename}' (ID: {active_doc.id})\n"
                    f"- Last Studied / Open Page: Page {active_page}\n"
                    f"- CONTINUATION MANDATE: When the student says 'continue', 'next page', or 'continue within the book', "
                    f"you MUST continue directly from Page {active_page} (or advance to Page {active_page + 1} if advancing). "
                    f"DO NOT restart from Page 1 (cover/intro) and DO NOT abandon the book to teach the alphabet!"
                )
                docs_section = f"{docs_section}\n{progress_prompt}"

        return board_history, docs_section

context_pipeline_service = ContextPipelineService()
