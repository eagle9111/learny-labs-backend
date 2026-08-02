from typing import Optional, Sequence, Tuple
from app.models.session import Session as SessionModel

class ContextPipelineService:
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
                f"CRITICAL DOCUMENT INSTRUCTIONS:\n"
                f"Whenever teaching or solving problems from a worksheet or lesson document, "
                f"YOU MUST IMMEDIATELY CALL `read_project_document` with the target filename to read the actual math problems, "
                f"text, and questions inside the document! NEVER guess or hallucinate math problems that are not inside the document."
            )

        return board_history, docs_section

context_pipeline_service = ContextPipelineService()
