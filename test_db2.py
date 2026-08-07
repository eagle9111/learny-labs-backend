import asyncio
from sqlalchemy import select, func
from app.db.connection import SessionLocal
# Import Session first to satisfy relationships
from app.models.session import Session
from app.models.active_board_item import ActiveBoardItem
from app.models.session_transcript import SessionTranscript
from app.models.session_memory import SessionMemory

async def check():
    session_id = "c0457027-702e-4ba8-9fec-73c6524624d0"
    async with SessionLocal() as db:
        # Check Transcripts
        txs = await db.execute(select(SessionTranscript).filter_by(session_id=session_id))
        all_txs = txs.scalars().all()
        t_len = sum(len(str(t.text)) for t in all_txs[-4:])
        
        # Check Board Items
        bds = await db.execute(select(ActiveBoardItem).filter_by(session_id=session_id))
        all_bds = bds.scalars().all()
        b_len = sum(len(str(b.content)) for b in all_bds if b.status == "visible")
        hidden_len = sum(len(str(b.content)) for b in all_bds if b.status == "hidden")
        
        # Check Memory
        mems = await db.execute(select(SessionMemory).filter_by(session_id=session_id))
        mem = mems.scalars().first()
        m_len = len(str(mem.summary)) if mem else 0
        
        # Check Lesson Plan (if attached)
        ses = await db.execute(select(Session).filter_by(id=session_id))
        sess = ses.scalars().first()
        p_len = len(str(sess.lesson_plan)) if sess and getattr(sess, 'lesson_plan', None) else 0

        print("--- CONTEXT SIZES (Characters, not tokens) ---")
        print(f"Recent Transcripts (last 4): {t_len} chars")
        print(f"Visible Board Items: {b_len} chars")
        print(f"Hidden Board Items: {hidden_len} chars")
        print(f"Memory Summary: {m_len} chars")
        print(f"Lesson Plan: {p_len} chars")

asyncio.run(check())
