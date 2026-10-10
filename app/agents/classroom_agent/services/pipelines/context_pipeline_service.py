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
                if not documents and not session.project_id:
                    res_docs = await db.execute(
                        select(ProjectDocument).filter(ProjectDocument.user_id == session.user_id).limit(10)
                    )
                    documents = res_docs.scalars().all()

                from app.shared.services.document_progress_service import document_progress_service
                active_doc, active_page = await document_progress_service.get_active_document_and_page(db, s_uuid)

                # Fetch real active board items currently visible on student screen
                from app.models.active_board_item import ActiveBoardItem
                res_board = await db.execute(
                    select(ActiveBoardItem)
                    .filter(ActiveBoardItem.session_id == s_uuid, ActiveBoardItem.status == "visible")
                    .order_by(ActiveBoardItem.created_at.asc())
                )
                visible_items = res_board.scalars().all()

                from app.agents.classroom_agent.services.hydration.history_builder import format_board_item
                board_lines = [format_board_item(item) for item in visible_items]

                if board_lines:
                    board_ctx = f"<current_blackboard>\nVISIBLE CARDS ON SCREEN (Total {len(board_lines)}):\n" + "\n".join(board_lines) + "\n(To clean stale or unrelated cards: call manage_board_grid(action='clear') or action='remove', item_id='<ID>')\n</current_blackboard>"
                else:
                    board_ctx = "<current_blackboard>\nBLACKBOARD IS EMPTY (0 cards on screen). You must post problem/lesson cards using manage_board_grid(action='add', ...).\n</current_blackboard>"

                board_history, docs_section = self.build_context_prompt(
                    session, documents=documents, active_doc=active_doc, active_page=active_page
                )
                
                parts = [board_ctx]
                if board_history.strip():
                    parts.append(board_history.strip())
                if docs_section.strip():
                    parts.append(docs_section.strip())

                if active_doc and active_page:
                    from app.shared.services.document_visual_service import get_cached_page
                    try:
                        page_content = await get_cached_page(active_doc, active_page)
                        if page_content:
                            parts.append(f"<active_document_memory>\n{page_content}\n"
                                     "A short follow-up such as 'continue' refers to this document and current exercise. "
                                     "Finish its pending step before moving to another exercise or page.\n</active_document_memory>")
                    except Exception as error:
                        parts.append(f"Active document: {active_doc.filename}; page {active_page}. "
                                     f"Visual reading unavailable: {error}. Retry read_project_document; do not invent content.")

                if documents:
                    try:
                        from app.shared.services.document_index_service import document_index_service
                        idx_info = await document_index_service.get_session_documents_index(
                            documents=list(documents),
                            active_doc_id=active_doc.id if active_doc else None,
                            cached_only=True,
                            session_goal=str(session.learning_goal or ""),
                            session_name=str(session.name or "")
                        )
                        related_context_prompt = idx_info.get("prompt_context", "")
                        if related_context_prompt.strip():
                            parts.append(related_context_prompt.strip())
                    except Exception:
                        pass
                    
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
        Formats board history and attached document context using DocumentOrchestratorService.
        Returns: (board_history_prompt, documents_prompt)
        """
        from app.shared.services.document_orchestrator_service import document_orchestrator
        doc_list = list(documents) if documents else []
        return document_orchestrator.build_orchestrated_context(
            session=session,
            documents=doc_list,
            active_doc=active_doc,
            active_page=active_page
        )

context_pipeline_service = ContextPipelineService()
