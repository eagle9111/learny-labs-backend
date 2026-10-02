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

                # Fetch real active board items currently visible on student screen
                from app.models.active_board_item import ActiveBoardItem
                res_board = await db.execute(
                    select(ActiveBoardItem)
                    .filter(ActiveBoardItem.session_id == s_uuid, ActiveBoardItem.status == "visible")
                    .order_by(ActiveBoardItem.created_at.asc())
                )
                visible_items = res_board.scalars().all()

                board_lines = []
                for item in visible_items:
                    content_str = str(item.content or "").strip()
                    if item.content_type == "image":
                        m = re.search(r'/api/v1/documents/([a-f0-9\-]+)/pages/(\d+)', content_str, re.IGNORECASE)
                        if m:
                            board_lines.append(f"- ID:{item.id}|image|Document Page {m.group(2)} ({content_str})")
                        else:
                            board_lines.append(f"- ID:{item.id}|image|{content_str}")
                    elif item.content_type == "json_quiz":
                        try:
                            import json
                            q_data = json.loads(content_str)
                            q_text = str(q_data.get("question", ""))[:80]
                            board_lines.append(f"- ID:{item.id}|json_quiz|Q: {q_text}")
                        except Exception:
                            board_lines.append(f"- ID:{item.id}|json_quiz|{content_str[:80]}")
                    elif len(content_str) > 120:
                        board_lines.append(f"- ID:{item.id}|{item.content_type}|{content_str[:120]}...")
                    else:
                        board_lines.append(f"- ID:{item.id}|{item.content_type}|{content_str}")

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
