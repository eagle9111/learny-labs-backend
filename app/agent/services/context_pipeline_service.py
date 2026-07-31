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
            doc_names = [getattr(d, 'filename', 'Attachment') for d in documents]
            docs_section = f"\nATTACHED DOCUMENTS: {', '.join(doc_names)}\nCheck attached documents FIRST for answers and formulas."

        return board_history, docs_section

context_pipeline_service = ContextPipelineService()
