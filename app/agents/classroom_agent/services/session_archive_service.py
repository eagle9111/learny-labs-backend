import logging
import uuid
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.common.text_sanitizer import sanitize_ai_text

logger = logging.getLogger(__name__)

class SessionArchiveService:
    async def save_classroom_transcript(
        self, db: AsyncSession, session_id: str, sender: str, text: str, input_tokens: int = 0, output_tokens: int = 0
    ) -> None:
        """
        Saves a single transcript chunk to the database for history tracking and token budget tracking.
        """
        cleaned_text = sanitize_ai_text(text) if sender == "ai" else (text or "").strip()
        if db and session_id and cleaned_text:
            try:
                tx = SessionTranscript(
                    session_id=uuid.UUID(session_id),
                    sender=sender,
                    text=cleaned_text,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens
                )
                db.add(tx)
                await db.commit()
            except Exception as e:
                logger.error(f"[SessionArchiveService] Failed to save transcript ({sender}): {e}")
                await db.rollback()

    async def save_image_as_document(self, db: AsyncSession, session_id: str, title: str, img_url: str) -> None:
        """
        Saves the searched image metadata as a SessionImage in the database,
        ensuring it is NOT mixed into the AI's memory context like ProjectDocuments are.
        """
        from app.models.session_image import SessionImage
        from app.models.session import Session as SessionModel
        try:
            s_uuid = uuid.UUID(session_id)
            result = await db.execute(select(SessionModel).filter(SessionModel.id == s_uuid))
            session_obj = result.scalars().first()
            if not session_obj:
                return

            result_img = await db.execute(select(SessionImage).filter(
                SessionImage.session_id == s_uuid,
                SessionImage.image_url == img_url
            ))
            existing = result_img.scalars().first()
            if existing:
                return

            doc = SessionImage(
                session_id=s_uuid,
                title=title,
                image_url=img_url
            )
            db.add(doc)
            await db.commit()
            logger.info(f"[SessionArchiveService] Saved image {title} as SessionImage for session {session_id}")
        except Exception as err:
            logger.error(f"[SessionArchiveService] Failed to save SessionImage: {err}")
            await db.rollback()

    async def save_classroom_board_note(self, db: AsyncSession, session_id: str, content_text: str, max_capacity: int = 5) -> None:
        """
        Saves blackboard note content, managing layout size constraints by evicting oldest notes.
        """
        if db and session_id and content_text and content_text.strip():
            try:
                s_uuid = uuid.UUID(session_id)
                result_notes = await db.execute(select(SessionBoardNote).filter(
                    SessionBoardNote.session_id == s_uuid
                ).order_by(SessionBoardNote.created_at.asc()))
                existing_notes = list(result_notes.scalars().all())

                while len(existing_notes) >= max_capacity:
                    evicted = existing_notes.pop(0)
                    await db.delete(evicted)
                    logger.info(f"[SessionArchiveService] Evicted board note ID {evicted.id} for session {session_id}")

                result_count = await db.execute(select(func.count(SessionBoardNote.id)).filter(SessionBoardNote.session_id == s_uuid))
                existing_count = result_count.scalar() or 0
                bn = SessionBoardNote(
                    session_id=s_uuid,
                    note_index=existing_count + 1,
                    content=content_text.strip()
                )
                db.add(bn)
                await db.commit()
                logger.info(f"[SessionArchiveService] Saved BoardNote #{existing_count + 1} for session {session_id}")
            except Exception as err:
                logger.error(f"[SessionArchiveService] Failed to save BoardNote: {err}")
                await db.rollback()

    async def cleanup_hidden_board_items(self, db: AsyncSession, session_id: str) -> None:
        """
        Cleans up hidden board items when session is ended or archived.
        """
        try:
            from app.agents.classroom_agent.services.board_manager_service import board_manager_service
            await board_manager_service.cleanup_hidden_items(db, session_id)
        except Exception as err:
            logger.error(f"[SessionArchiveService] Failed to cleanup hidden items: {err}")

session_archive_service = SessionArchiveService()

