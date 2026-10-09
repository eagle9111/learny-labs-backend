"""Recognize legacy HTML lessons without turning ordinary code examples into simulations."""
import json
import re
import uuid
from sqlalchemy import select, update
from app.models.active_board_item import ActiveBoardItem
from app.models.session_board_history import SessionBoardHistory


def is_html_simulation(payload):
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (ValueError, TypeError):
            return False
    if not isinstance(payload, dict):
        return False
    language = str(payload.get('language', '')).lower()
    title = str(payload.get('title', ''))
    code = str(payload.get('code', ''))
    return language in {'html', 'react', 'jsx', 'tsx'} and bool(code.strip()) and (
        payload.get('render_format') == 'html' or
        bool(re.search(r'simulat|simulat[eo]r|visualiz|visualis|محاكاة', title, re.I))
    )


async def promote_saved_html_simulations(db, session_id):
    """Reclassify saved HTML lessons after session ownership has been checked."""
    session_uuid = uuid.UUID(str(session_id))
    result = await db.execute(select(SessionBoardHistory).where(
        SessionBoardHistory.session_id == session_uuid,
        SessionBoardHistory.content_type == 'code_node',
        SessionBoardHistory.action == 'add',
    ))
    board_ids = set()
    changed = False
    for record in result.scalars().all():
        if is_html_simulation(record.content):
            record.content_type = 'simulation'
            changed = True
            if record.item_id:
                board_ids.add(record.item_id)
    if board_ids:
        await db.execute(update(SessionBoardHistory).where(
            SessionBoardHistory.session_id == session_uuid,
            SessionBoardHistory.item_id.in_(board_ids),
            SessionBoardHistory.content_type == 'code_node',
        ).values(content_type='simulation'))
        ids = []
        for item_id in board_ids:
            try:
                ids.append(uuid.UUID(item_id))
            except ValueError:
                continue
        await db.execute(update(ActiveBoardItem).where(
            ActiveBoardItem.session_id == session_uuid,
            ActiveBoardItem.id.in_(ids),
            ActiveBoardItem.content_type == 'code_node',
        ).values(content_type='simulation'))
    if changed:
        await db.commit()
