import asyncio
from sqlalchemy import select, func
from app.db.connection import SessionLocal
from app.models.active_board_item import ActiveBoardItem
from app.models.session_transcript import SessionTranscript
from app.models.session_memory import SessionMemory

async def check():
    session_id = "c0457027-702e-4ba8-9fec-73c6524624d0"
    async with SessionLocal() as db:
        # Check Transcripts
        txs = await db.execute(select(SessionTranscript).filter_by(session_id=session_id))
        t_len = sum(len(str(t.text)) for t in txs.scalars().all())
        
        # Check Board Items
        bds = await db.execute(select(ActiveBoardItem).filter_by(session_id=session_id))
        b_len = sum(len(str(b.content)) for b in bds.scalars().all())
        
        # Check Memory
        mems = await db.execute(select(SessionMemory).filter_by(session_id=session_id))
        mem = mems.scalars().first()
        m_len = len(str(mem.summary)) if mem else 0
        
        print(f"Transcripts String Length: {t_len}")
        print(f"Board Items String Length: {b_len}")
        print(f"Memory String Length: {m_len}")

asyncio.run(check())
