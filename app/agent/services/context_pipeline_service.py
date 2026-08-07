from typing import Optional, Sequence, Tuple
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import joinedload
from app.models.session import Session as SessionModel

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
                # We could fetch documents if we had them mapped, but for now we pass None
                # or fetch them if they are stored in the DB.
                # The original signature takes `documents: Optional[Sequence] = None`.
                board_history, docs_section = self.build_context_prompt(session, documents=None)
                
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
                fpath = getattr(d, 'file_path', '')
                doc_info.append(f"- Filename: '{fname}' | URL: {fpath}")
            
            docs_list_str = "\n".join(doc_info)
            docs_section = (
                f"\nATTACHED LESSON DOCUMENTS:\n{docs_list_str}\n"
                f"When teaching from or answering questions about any attached document, "
                f"always invoke `read_project_document` with the target filename to access the actual content. "
                f"Base all document-related responses on retrieved text, not assumptions."
            )

        return board_history, docs_section

context_pipeline_service = ContextPipelineService()
