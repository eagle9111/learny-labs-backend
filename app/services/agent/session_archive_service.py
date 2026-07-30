import logging
import uuid
from sqlalchemy.orm import Session
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote

logger = logging.getLogger(__name__)

class SessionArchiveService:
    def save_classroom_transcript(self, db: Session, session_id: str, sender: str, text: str) -> None:
        """
        Saves a single transcript chunk to the database for history tracking.
        """
        if db and session_id and text and text.strip():
            try:
                tx = SessionTranscript(
                    session_id=uuid.UUID(session_id),
                    sender=sender,
                    text=text.strip()
                )
                db.add(tx)
                db.commit()
            except Exception as e:
                logger.error(f"[SessionArchiveService] Failed to save transcript ({sender}): {e}")
                db.rollback()

    def save_image_as_document(self, db: Session, session_id: str, title: str, img_url: str) -> None:
        """
        Saves the searched image metadata as a ProjectDocument in the database.
        """
        from app.models.project_document import ProjectDocument
        from app.models.session import Session as SessionModel
        try:
            s_uuid = uuid.UUID(session_id)
            session_obj = db.query(SessionModel).filter(SessionModel.id == s_uuid).first()
            if not session_obj or not session_obj.project_id:
                return

            existing = db.query(ProjectDocument).filter(
                ProjectDocument.project_id == session_obj.project_id,
                ProjectDocument.file_path == img_url
            ).first()
            if existing:
                return

            ext = ".svg" if img_url.lower().endswith(".svg") else ".png"
            doc = ProjectDocument(
                user_id=session_obj.user_id,
                project_id=session_obj.project_id,
                filename=f"{title}{ext}",
                file_path=img_url,
                size_bytes=0
            )
            db.add(doc)
            db.commit()
            logger.info(f"[SessionArchiveService] Saved image {title} as ProjectDocument for session {session_id}")
        except Exception as err:
            logger.error(f"[SessionArchiveService] Failed to save image as document: {err}")
            db.rollback()

    def save_classroom_board_note(self, db: Session, session_id: str, content_text: str, max_capacity: int = 5) -> None:
        """
        Saves blackboard note content, managing layout size constraints by evicting oldest notes.
        """
        if db and session_id and content_text and content_text.strip():
            try:
                s_uuid = uuid.UUID(session_id)
                existing_notes = db.query(SessionBoardNote).filter(
                    SessionBoardNote.session_id == s_uuid
                ).order_by(SessionBoardNote.created_at.asc()).all()

                while len(existing_notes) >= max_capacity:
                    evicted = existing_notes.pop(0)
                    db.delete(evicted)
                    logger.info(f"[SessionArchiveService] Evicted board note ID {evicted.id} for session {session_id}")

                existing_count = db.query(SessionBoardNote).filter(SessionBoardNote.session_id == s_uuid).count()
                bn = SessionBoardNote(
                    session_id=s_uuid,
                    note_index=existing_count + 1,
                    content=content_text.strip()
                )
                db.add(bn)
                db.commit()
                logger.info(f"[SessionArchiveService] Saved BoardNote #{existing_count + 1} for session {session_id}")
            except Exception as err:
                logger.error(f"[SessionArchiveService] Failed to save BoardNote: {err}")
                db.rollback()

session_archive_service = SessionArchiveService()
