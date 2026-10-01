from typing import Optional, Sequence, Tuple
import uuid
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

                board_history, docs_section = self.build_context_prompt(session, documents=documents)
                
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
    def build_context_prompt(session: SessionModel, documents: Optional[Sequence] = None) -> Tuple[str, str]:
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
                doc_info.append(f"- Document: '{fname}' | Page 1 Visual Image: /api/v1/documents/{d_id}/pages/1")
            
            docs_list_str = "\n".join(doc_info)
            docs_section = (
                f"\nATTACHED STUDENT WORKSHEETS & PROJECT DOCUMENTS:\n{docs_list_str}\n\n"
                f"CRITICAL DOCUMENT & STUDY WORKFLOW INSTRUCTIONS:\n"
                f"1. The student has uploaded the above study material(s) / worksheet(s) / book(s) to this project.\n"
                f"2. Whenever the student asks a question about their material or wants to solve a problem, invoke `read_project_document` to understand the context, problems, formulas, and diagrams.\n"
                f"3. UNDERSTAND CONTEXT & STUDY (NOT MEANT FOR RAW OCR DUMPS): Your job is to understand the concepts and questions in the material and actively study/teach them with the student. Do NOT just dump raw OCR text onto the board or recite lines of transcription.\n"
                f"4. BOOKS & LARGE PDFs: You are not meant to OCR a full book end-to-end. Focus on the specific chapter, page range, or exercise the student is currently studying.\n"
                f"5. To display any page visually on the student's board, call: `manage_board_grid(action='add', content_type='image', content='/api/v1/documents/{{doc_id}}/pages/{{page_num}}', title='{{filename}} - Page {{page_num}}')`.\n"
                f"6. HONESTY & TRANSPARENCY: If an image or page is blurry or cut off, honestly state what was deciphered and ask the student to clarify any missing numbers. Never claim false completion on partial text."
            )

        return board_history, docs_section

context_pipeline_service = ContextPipelineService()
