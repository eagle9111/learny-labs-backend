import asyncio
import sys
import os
import logging

sys.path.insert(0, os.path.abspath(os.path.dirname(os.path.dirname(__file__))))

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy.orm import selectinload
from app.db.connection import SessionLocal
from app.models.session import Session
from app.models.session_report import SessionReport
from app.models.user import User
from app.models.project import Project
from app.models.user_persona_profile import UserPersonaProfile
from app.models.session_transcript import SessionTranscript
from app.models.session_board_note import SessionBoardNote
from app.models.session_memory import SessionMemory
from app.models.session_lesson_plan import SessionLessonPlan
from app.models.user_connector import UserConnector
from app.models.session_image import SessionImage
from app.models.session_board_history import SessionBoardHistory
from app.models.project_document import ProjectDocument
from app.models.active_board_item import ActiveBoardItem
from app.agents.classroom_agent.services.session_report_service import session_report_service

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("backfill")

async def main():
    async with SessionLocal() as db:
        # Find all sessions that have NO session report
        logger.info("Looking for sessions without reports...")
        
        # We can find them by doing a left outer join or just checking if session.report is None
        # Let's get all sessions
        result = await db.execute(select(Session).options(selectinload(Session.report)))
        sessions = result.scalars().all()
        
        missing_count = 0
        for session in sessions:
            if session.report is None:
                missing_count += 1
                logger.info(f"Generating report for session {session.id} ({session.name})...")
                try:
                    await session_report_service.generate_session_report(db, str(session.id))
                except Exception as e:
                    logger.error(f"Failed to generate report for {session.id}: {e}")
                
                # Sleep briefly to avoid rate limiting
                await asyncio.sleep(2)
        
        logger.info(f"Backfill complete! Processed {missing_count} sessions.")

if __name__ == "__main__":
    asyncio.run(main())
