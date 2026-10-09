import inspect
import uuid
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session as SyncSession
from starlette.requests import Request
from app.api.v1.routes.sessions import update_simulation_status
from app.models.session_board_history import SessionBoardHistory
from app.schemas.session_board_history_schema import UpdateMediaStatusRequest


@pytest.mark.asyncio
@pytest.mark.parametrize('reference', ['active', 'history'])
async def test_runtime_status_resolves_both_ids_and_updates_only_latest_simulation(reference):
    engine = create_engine('sqlite:///:memory:')
    SessionBoardHistory.__table__.create(engine)
    session_id, board_id, other_session = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    with SyncSession(engine) as sql:
        def history(session, seconds, content_type='simulation'):
            return SessionBoardHistory(session_id=session, item_id=str(board_id), action='add',
                content_type=content_type, content='{}', status='working',
                created_at=datetime(2026, 1, 1) + timedelta(seconds=seconds))
        older, current, other, text = history(session_id, 0), history(session_id, 1), history(other_session, 2), history(session_id, 3, 'text')
        hidden = history(session_id, 4); hidden.action = 'hide'
        sql.add_all([older, current, other, text, hidden]); sql.commit()
        owned = MagicMock(); owned.scalars.return_value.first.return_value = SimpleNamespace(id=session_id)
        async def execute(statement):
            if statement.column_descriptions[0]['entity'] is SessionBoardHistory:
                return sql.execute(statement)
            return owned
        db = SimpleNamespace(execute=AsyncMock(side_effect=execute), commit=AsyncMock(side_effect=sql.commit))
        result = await inspect.unwrap(update_simulation_status)(
            request=Request({'type':'http'}), session_id=str(session_id),
            item_id=str(board_id if reference == 'active' else current.id),
            payload=UpdateMediaStatusRequest(status='failed'), db=db,
            current_user=SimpleNamespace(id=uuid.uuid4()),
        )
        assert result['id'] == str(current.id)
        assert current.status == 'failed'
        assert older.status == other.status == text.status == hidden.status == 'working'
    engine.dispose()


@pytest.mark.asyncio
async def test_runtime_status_keeps_session_ownership_check():
    result = MagicMock(); result.scalars.return_value.first.return_value = None
    db = SimpleNamespace(execute=AsyncMock(return_value=result), commit=AsyncMock())
    with pytest.raises(HTTPException) as error:
        await inspect.unwrap(update_simulation_status)(
            request=Request({'type':'http'}), session_id=str(uuid.uuid4()), item_id=str(uuid.uuid4()),
            payload=UpdateMediaStatusRequest(status='failed'), db=db,
            current_user=SimpleNamespace(id=uuid.uuid4()),
        )
    assert error.value.status_code == 404
    db.commit.assert_not_called()


@pytest.mark.asyncio
async def test_saved_payload_survives_reopening_and_placeholder_cleanup():
    import json
    from app.models.active_board_item import ActiveBoardItem
    from app.models.session import Session
    from app.agents.classroom_agent.services.board_manager_service import BoardManagerService
    from app.api.v1.routes.sessions import get_session_media_simulations
    engine = create_engine('sqlite:///:memory:')
    ActiveBoardItem.__table__.create(engine)
    SessionBoardHistory.__table__.create(engine)
    session_id = uuid.uuid4()
    content = json.dumps({'title': 'Bubble sort', 'code': 'ctx.fillRect(0,0,width,height)', 'parameters_json': '[]'})
    with SyncSession(engine) as sql:
        owned = MagicMock(); owned.scalars.return_value.first.return_value = SimpleNamespace(id=session_id)
        async def execute(statement):
            if statement.column_descriptions[0].get('entity') is Session:
                return owned
            return sql.execute(statement)
        db = SimpleNamespace(execute=AsyncMock(side_effect=execute), add=sql.add,
            flush=AsyncMock(side_effect=sql.flush), commit=AsyncMock(side_effect=sql.commit))
        manager = BoardManagerService()
        placeholder = ActiveBoardItem(session_id=session_id, content_type='text', priority='high',
            content='Building interactive simulation & controls in the background...', status='visible')
        lesson = ActiveBoardItem(session_id=session_id, content_type='text', priority='high',
            content='Compare neighboring values', status='visible')
        sql.add_all([placeholder, lesson]); sql.commit()
        first, _ = await manager.add_item(db, str(session_id), content, 'simulation', 'high', status='working')
        await manager.remove_simulation_placeholders(db, str(session_id))
        await db.commit()
        second, _ = await manager.add_item(db, str(session_id), content, 'simulation', 'high')
        assert first['item']['id'] == second['item']['id']
        assert second['item']['content'] == content
        assert placeholder.status == 'hidden'
        assert lesson.status == 'visible'
        # Runtime failure must not erase a saved lesson from the archive.
        archive = sql.query(SessionBoardHistory).filter_by(action='add', content_type='simulation').one()
        archive.status = 'failed'; sql.commit(); sql.expire_all()
        result = await inspect.unwrap(get_session_media_simulations)(
            request=Request({'type':'http'}), session_id=str(session_id), page=1, page_size=10,
            db=db, current_user=SimpleNamespace(id=uuid.uuid4()))
        assert result['total'] == 1
        assert result['items'][0].content == content
    engine.dispose()


@pytest.mark.asyncio
async def test_saved_html_simulations_are_promoted_and_visible_without_losing_code():
    import json
    from app.models.active_board_item import ActiveBoardItem
    from app.models.session import Session
    from app.api.v1.routes.sessions import get_session_media_simulations
    engine = create_engine('sqlite:///:memory:')
    ActiveBoardItem.__table__.create(engine)
    SessionBoardHistory.__table__.create(engine)
    session_id, other_id = uuid.uuid4(), uuid.uuid4()
    html = json.dumps({'title':'Wobble Sort Algorithm Visualizer','language':'html',
        'code':'<canvas></canvas>', 'js':'window.lesson=true', 'css':'canvas{width:100%}'})
    with SyncSession(engine) as sql:
        active = ActiveBoardItem(session_id=session_id,content_type='code_node',content=html,priority='high',status='visible')
        sql.add(active); sql.flush()
        saved = SessionBoardHistory(session_id=session_id,item_id=str(active.id),action='add',content_type='code_node',content=html,status='success')
        example = SessionBoardHistory(session_id=session_id,action='add',content_type='code_node',content=json.dumps({'title':'Hello world','language':'html','code':'<p>Hello</p>'}),status='success')
        other = SessionBoardHistory(session_id=other_id,action='add',content_type='code_node',content=html,status='success')
        sql.add_all([saved,example,other]); sql.commit()
        owned = MagicMock(); owned.scalars.return_value.first.return_value = SimpleNamespace(id=session_id)
        async def execute(statement):
            if getattr(statement,'column_descriptions', [{}])[0].get('entity') is Session:
                return owned
            return sql.execute(statement)
        db = SimpleNamespace(execute=AsyncMock(side_effect=execute),commit=AsyncMock(side_effect=sql.commit))
        args = dict(request=Request({'type':'http'}),session_id=str(session_id),page=1,page_size=10,db=db,current_user=SimpleNamespace(id=uuid.uuid4()))
        first = await inspect.unwrap(get_session_media_simulations)(**args)
        second = await inspect.unwrap(get_session_media_simulations)(**args)
        assert first['total'] == second['total'] == 1
        assert second['items'][0].id == saved.id
        assert second['items'][0].content == html
        assert active.content_type == saved.content_type == 'simulation'
        assert example.content_type == other.content_type == 'code_node'
    engine.dispose()
