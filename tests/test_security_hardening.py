"""Isolated security regressions; all database and provider access is mocked."""
from contextlib import asynccontextmanager
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
import uuid

import httpx
import pytest
from fastapi import FastAPI, HTTPException, Response
from jose import jwt
from starlette.requests import Request
from app.core.config import get_settings
from app.core.rate_limiter import get_real_ip, get_user_or_ip
from app.core.csrf_middleware import CSRFHeaderMiddleware
from app.core.exceptions import _get_cors_headers
from app.security import jwt_handler
from app.api.v1.routes import auth, stt
from app.api.v1.routes.admin import auth as admin_auth
from app.common.enums import OrgUserRole, PaymentStatus


def request(headers=(), path='/api/v1/auth/refresh'):
    return Request({'type': 'http', 'method': 'POST', 'path': path,
                    'headers': [(k.lower().encode(), v.encode()) for k, v in headers],
                    'query_string': b'', 'client': ('203.0.113.20', 1234),
                    'server': ('localhost', 80), 'scheme': 'http'})


def result(value):
    res = MagicMock()
    res.scalars.return_value.first.return_value = value
    res.scalar_one_or_none.return_value = value
    return res


@pytest.mark.parametrize('headers', [
    [('CF-Connecting-IP', '198.51.100.1')],
    [('X-Forwarded-For', '198.51.100.2, 127.0.0.1')],
    [('Authorization', 'Bearer forged-token')],
    [('Cookie', 'access_token=forged-token')],
])
def test_untrusted_identity_cannot_change_rate_bucket(headers):
    req = request(headers)
    assert get_real_ip(req) == '203.0.113.20'
    assert get_user_or_ip(req) == '203.0.113.20'


def test_authenticated_identity_is_stable_across_tokens():
    req = request([('Authorization', 'Bearer anything')])
    req.state.authenticated_user_id = 'verified-user'
    assert get_user_or_ip(req) == 'user:verified-user'


@pytest.mark.parametrize('is_refresh', [False, True])
def test_token_issuance_is_unique(is_refresh):
    issue = jwt_handler.create_refresh_token if is_refresh else jwt_handler.create_access_token
    first, second = issue('user'), issue('user')
    assert first != second
    assert jwt_handler.verify_token(first, is_refresh) == 'user'
    assert jwt_handler.verify_token(second, is_refresh) == 'user'


@pytest.mark.parametrize('is_refresh', [False, True])
@pytest.mark.parametrize('missing', ['exp', 'sub'])
def test_required_jwt_claims(is_refresh, missing):
    settings = get_settings()
    claims = {'sub': 'user', 'exp': datetime.now(timezone.utc) + timedelta(minutes=5),
              'type': 'refresh' if is_refresh else 'access'}
    del claims[missing]
    token = jwt.encode(claims, settings.JWT_REFRESH_SECRET_KEY if is_refresh else settings.JWT_SECRET_KEY,
                       algorithm=settings.JWT_ALGORITHM)
    assert jwt_handler.verify_token(token, is_refresh) is None


@pytest.mark.parametrize('origin', ['https://attacker.vercel.app', 'https://attacker.ngrok.app',
                                   'https://learny-labs.com.attacker.example', 'null'])
def test_error_response_does_not_trust_shared_hosting(origin):
    assert _get_cors_headers(request([('Origin', origin)])) == {}


@pytest.mark.asyncio
@pytest.mark.parametrize('path', ['/api/v1/auth/refresh', '/api/v1/pricing/calculate', '/api/v1/auth/logout'])
async def test_cross_origin_write_is_rejected_even_on_exempt_paths(path):
    app = FastAPI()
    app.add_middleware(CSRFHeaderMiddleware)
    @app.post(path)
    async def write():
        return {'ok': True}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        response = await client.post(path, headers={'Origin': 'https://attacker.vercel.app',
                                                   'X-Requested-With': 'XMLHttpRequest'})
        assert response.status_code == 403
        response = await client.post(path, headers={'Origin': get_settings().cors_origins_list[0],
                                                   'X-Requested-With': 'XMLHttpRequest'})
        assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize('module', [auth, admin_auth])
async def test_recently_revoked_refresh_is_rejected(module, monkeypatch):
    db = AsyncMock()
    db.execute.return_value = result(SimpleNamespace(blocked_at=datetime.now(timezone.utc)))
    service = AsyncMock()
    monkeypatch.setattr(auth, 'refresh_user_token', service)
    req = request([('X-Refresh-Token', 'revoked')])
    fn = module.refresh_token if module is auth else module.admin_refresh_token
    with pytest.raises(HTTPException) as exc:
        await fn.__wrapped__(request=req, response=Response(), db=db)
    assert exc.value.status_code == 401
    service.assert_not_awaited()
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize('module', [auth, admin_auth])
@pytest.mark.parametrize('wins', [True, False])
async def test_refresh_rotation_requires_atomic_claim(module, monkeypatch, wins):
    from app.shared.services import auth_service, token_cleanup_service
    user = SimpleNamespace(id=uuid.uuid4(), role=OrgUserRole.SUPER_ADMIN)
    service = AsyncMock(return_value=(user, 'new-access', 'new-refresh'))
    monkeypatch.setattr(auth, 'refresh_user_token', service)
    monkeypatch.setattr(auth_service, 'refresh_user_token', service)
    monkeypatch.setattr(token_cleanup_service, 'maybe_cleanup_blocklist', AsyncMock())
    db = AsyncMock()
    db.execute.side_effect = [result(None), result('claimed' if wins else None)]
    response = Response()
    fn = module.refresh_token if module is auth else module.admin_refresh_token
    req = request([('X-Refresh-Token', 'old-refresh')])
    if wins:
        output = await fn.__wrapped__(request=req, response=response, db=db)
        assert output['access_token'] == 'new-access'
        db.commit.assert_awaited_once()
        assert 'set-cookie' in response.headers
    else:
        with pytest.raises(HTTPException) as exc:
            await fn.__wrapped__(request=req, response=response, db=db)
        assert exc.value.status_code == 401
        db.rollback.assert_awaited_once()
        db.commit.assert_not_awaited()
        assert 'set-cookie' not in response.headers
    from sqlalchemy.dialects import postgresql
    sql = str(db.execute.call_args_list[-1].args[0].compile(dialect=postgresql.dialect()))
    assert 'ON CONFLICT (jti) DO NOTHING RETURNING' in sql


@pytest.mark.asyncio
@pytest.mark.parametrize('reason', ['origin', 'auth', 'credits', 'rate', 'lock'])
async def test_stt_rejection_never_opens_paid_provider(reason, monkeypatch):
    ws = MagicMock()
    ws.headers = {'origin': 'https://attacker.vercel.app'} if reason == 'origin' else {}
    ws.close = AsyncMock()
    ws.accept = AsyncMock()
    user = SimpleNamespace(id=uuid.uuid4(), credits=0 if reason == 'credits' else 100)
    authenticate = AsyncMock(return_value=user)
    if reason == 'auth':
        authenticate.side_effect = HTTPException(status_code=401)
    monkeypatch.setattr(stt, 'get_current_user', authenticate)
    monkeypatch.setattr(stt, 'run_in_threadpool', AsyncMock(return_value=reason != 'rate'))
    @asynccontextmanager
    async def unavailable(*args, **kwargs):
        raise RuntimeError('unavailable')
        yield
    monkeypatch.setattr(stt.distributed_lock_service, 'acquire', unavailable)
    provider = AsyncMock()
    monkeypatch.setattr(stt.deepgram_streaming_service, 'stream_audio_session', provider)
    await stt.websocket_stt_stream(ws, language='en-US', db=AsyncMock())
    ws.accept.assert_not_awaited()
    ws.close.assert_awaited()
    provider.assert_not_awaited()


@pytest.mark.asyncio
async def test_payment_settled_callback_does_not_reaward(monkeypatch):
    from app.shared.services import payment_service
    tx = SimpleNamespace(status=PaymentStatus.SUCCESS.value, callback_count=1, audit_trail=[])
    db = AsyncMock()
    db.execute.return_value = result(tx)
    gateway = AsyncMock()
    monkeypatch.setattr(payment_service.whish_client, 'get_payment_status', gateway)
    await payment_service.process_whish_callback(db, 'external', True)
    gateway.assert_not_awaited()
    assert db.execute.await_count == 1
    sql = str(db.execute.call_args.args[0])
    assert 'FOR UPDATE' in sql
    assert db.execute.call_args.args[0].get_execution_options()['populate_existing']
    db.commit.assert_awaited_once()


@pytest.mark.asyncio
@pytest.mark.parametrize('success', [True, False])
async def test_payment_requires_gateway_success_and_locks_current_balance(monkeypatch, success):
    from app.shared.services import payment_service, email_service
    tx = SimpleNamespace(status=PaymentStatus.PENDING.value, callback_count=0, audit_trail=[],
                         currency='USD', credits=100, user_id=uuid.uuid4(), user_email='user@example.com',
                         ip_address=None, external_id='external', plan_name='Plan', amount=5,
                         created_at=datetime.now(timezone.utc))
    user = SimpleNamespace(credits=50, email=tx.user_email, full_name='User')
    db = AsyncMock()
    db.add = MagicMock()
    db.execute.side_effect = [result(tx), result(user)]
    monkeypatch.setattr(payment_service.whish_client, 'get_payment_status',
                        AsyncMock(return_value={'status': success, 'data': {'collectStatus': 'success'}}))
    async def receipt(**kwargs):
        db.commit.assert_awaited_once()
    monkeypatch.setattr(email_service, 'send_payment_receipt_email', receipt)
    await payment_service.process_whish_callback(db, 'external', True)
    import asyncio
    await asyncio.sleep(0)
    if success:
        assert user.credits == 150
        assert tx.status == PaymentStatus.SUCCESS.value
        stmt = db.execute.call_args_list[1].args[0]
        assert 'FOR UPDATE' in str(stmt)
        assert stmt.get_execution_options()['populate_existing']
    else:
        assert user.credits == 50
        assert tx.status != PaymentStatus.SUCCESS.value
        assert db.execute.await_count == 1


@pytest.mark.asyncio
async def test_refunded_callback_cannot_award_credits_again(monkeypatch):
    from app.shared.services import payment_service
    tx = SimpleNamespace(status=PaymentStatus.REFUNDED.value, callback_count=1, audit_trail=[])
    db = AsyncMock()
    db.execute.return_value = result(tx)
    gateway = AsyncMock()
    monkeypatch.setattr(payment_service.whish_client, 'get_payment_status', gateway)
    await payment_service.process_whish_callback(db, 'external', True)
    gateway.assert_not_awaited()
    assert tx.status == PaymentStatus.REFUNDED.value


@pytest.mark.asyncio
async def test_transfer_checks_current_balance_under_ordered_locks():
    from app.shared.services.credit_transfer_service import execute_credit_transfer
    sender = SimpleNamespace(id=uuid.uuid4(), credits=100)
    recipient = SimpleNamespace(id=uuid.uuid4(), credits=100, is_active=True)
    current_sender = SimpleNamespace(id=sender.id, credits=10)
    db = AsyncMock()
    rows = result(None)
    rows.scalars.return_value.all.return_value = [current_sender, recipient]
    db.execute.return_value = rows
    with pytest.raises(HTTPException) as exc:
        await execute_credit_transfer(db=db, sender=sender, recipient_id=recipient.id, credits=25)
    assert exc.value.status_code == 400
    stmt = db.execute.call_args.args[0]
    assert 'ORDER BY users.id FOR UPDATE' in str(stmt)
    assert stmt.get_execution_options()['populate_existing']
    assert recipient.credits == 100
    db.commit.assert_not_awaited()


@pytest.mark.asyncio
async def test_real_cors_preflight_rejects_unlisted_origins():
    from app.main import app
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
        for origin, status in [('https://attacker.vercel.app', 400),
                               ('https://attacker.ngrok.app', 400),
                               (get_settings().cors_origins_list[0], 200)]:
            response = await client.options('/api/v1/auth/refresh', headers={
                'Origin': origin, 'Access-Control-Request-Method': 'POST',
                'Access-Control-Request-Headers': 'X-Requested-With',
            })
            assert response.status_code == status
            if status == 400:
                assert 'access-control-allow-origin' not in response.headers


@pytest.mark.asyncio
@pytest.mark.parametrize('chunks', [[b'x' * (256 * 1024 + 1)], [b'x' * (256 * 1024)] * 33])
async def test_speech_audio_limits_stop_upstream_forwarding(monkeypatch, chunks):
    import asyncio
    from app.shared.services import deepgram_service
    monkeypatch.setattr(get_settings(), 'DEEPGRAM_STT', 'test-key')
    upstream = MagicMock()
    upstream.send = AsyncMock()
    async def events():
        await asyncio.Event().wait()
        yield 'unused'
    upstream.__aiter__.side_effect = events
    @asynccontextmanager
    async def connect(*args, **kwargs):
        yield upstream
    monkeypatch.setattr(deepgram_service.websockets, 'connect', connect)
    ws = MagicMock()
    ws.send_text = AsyncMock()
    ws.close = AsyncMock()
    ws.receive = AsyncMock(side_effect=[{'type': 'websocket.receive', 'bytes': data} for data in chunks])
    await deepgram_service.deepgram_streaming_service.stream_audio_session(ws)
    ws.close.assert_awaited_once()
    assert ws.close.call_args.kwargs['code'] == 1009
    assert upstream.send.await_count == len(chunks) - 1


@pytest.mark.asyncio
async def test_speech_session_is_authenticated_bounded_and_exclusive(monkeypatch):
    ws = MagicMock()
    ws.headers = {}
    ws.accept = AsyncMock()
    ws.close = AsyncMock()
    db = AsyncMock()
    user = SimpleNamespace(id=uuid.uuid4(), credits=100)
    monkeypatch.setattr(stt, 'get_current_user', AsyncMock(return_value=user))
    monkeypatch.setattr(stt, 'run_in_threadpool', AsyncMock(return_value=True))
    calls = []
    @asynccontextmanager
    async def lock(*args, **kwargs):
        calls.append((args, kwargs))
        yield True
    monkeypatch.setattr(stt.distributed_lock_service, 'acquire', lock)
    provider = AsyncMock()
    monkeypatch.setattr(stt.deepgram_streaming_service, 'stream_audio_session', provider)
    import asyncio
    real_wait = asyncio.wait_for
    timeouts = []
    async def wait(work, timeout):
        timeouts.append(timeout)
        return await real_wait(work, timeout)
    monkeypatch.setattr(stt.asyncio, 'wait_for', wait)
    await stt.websocket_stt_stream(ws, language='en-US', db=db)
    db.rollback.assert_awaited_once()
    ws.accept.assert_awaited_once()
    provider.assert_awaited_once()
    assert timeouts == [120]
    assert calls[0][0] == (f'stt:{user.id}',)
    assert calls[0][1]['require_distributed'] == (get_settings().ENVIRONMENT.lower() == 'production')
