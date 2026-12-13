"""Links de orçamento e de nova senha sem dados internos, e empresa sem segredos.

Roda sem MongoDB real (mongomock-motor).
"""
import asyncio
import base64
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import jwt
import pytest

os.environ.setdefault('MONGO_URL', 'mongodb://localhost:27017')
os.environ.setdefault('DB_NAME', 'techservice_test')
os.environ.setdefault('JWT_SECRET', 'test-secret-with-at-least-32-bytes!!')
os.environ.setdefault('APP_URL', 'https://app.example.com')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

import core  # noqa: E402
import orders  # noqa: E402
import auth_routes  # noqa: E402


@pytest.fixture
def env(monkeypatch):
    from mongomock_motor import AsyncMongoMockClient
    from fastapi.testclient import TestClient
    import server

    mock = AsyncMongoMockClient()
    monkeypatch.setattr(core, 'mongo_client', lambda: mock)
    monkeypatch.setitem(server._indexes, 'ready', True)

    async def no_notify(*a, **k):
        return None
    monkeypatch.setattr(orders, 'notify', no_notify)

    db = mock[os.environ['DB_NAME']]
    company_id = str(uuid.uuid4())
    run = asyncio.run
    run(db.companies.insert_one({
        'id': company_id, 'company_id': company_id, 'name': 'Empresa', 'code': 'ABC123', 'niche': 'assistance',
        'custom_fields': [], 'demo': False, 'counter': 1000,
        'logo_path': 'profiles/x/y.png',
        'payment_settings': {'gateway_api_key': 'SEGREDO-GATEWAY', 'oauth_access_token': 'SEGREDO-OAUTH',
                             'oauth_refresh_token': 'SEGREDO-REFRESH', 'pix_key': 'chave'},
    }))
    user = {'id': str(uuid.uuid4()), 'company_id': company_id, 'name': 'Admin', 'email': 'admin@example.com',
            'role': 'admin', 'active': True, 'password_hash': auth_routes.hash_password('senha-antiga-123')}
    run(db.users.insert_one(dict(user)))
    token = jwt.encode({'sub': user['id'], 'company_id': company_id, 'scope': 'session',
                        'exp': datetime.now(timezone.utc) + timedelta(hours=1)},
                       os.environ['JWT_SECRET'], algorithm='HS256')
    order_id = str(uuid.uuid4())
    run(db.orders.insert_one({
        'id': order_id, 'company_id': company_id, 'number': 1001, 'client_id': 'c1', 'client_name': 'Cliente',
        'item': 'Notebook', 'problem': 'Não liga', 'diagnosis': 'Fonte queimada', 'status': 'diagnosis',
        'quote': [{'description': 'Fonte', 'quantity': 1, 'unit_price': 100}], 'total': 100, 'paid': 0,
        'version': 1, 'created_at': core.now(),
    }))
    with TestClient(server.app) as client:
        yield {'client': client, 'db': db, 'headers': {'Authorization': f'Bearer {token}'},
               'order_id': order_id, 'company_id': company_id, 'user': user}


def new_link(e):
    r = e['client'].post(f"/api/orders/{e['order_id']}/approval-link", headers=e['headers'])
    assert r.status_code == 200, r.text
    url = r.json()['approval_url']
    assert url.startswith('https://app.example.com/p/')
    return url.rsplit('/p/', 1)[1]


def test_approval_link_is_opaque(env):
    code = new_link(env)
    # Sem estrutura de JWT e sem nenhum ID dentro, nem decodificando base64.
    assert '.' not in code and len(code) >= 40
    decoded = base64.urlsafe_b64decode(code + '=' * (-len(code) % 4))
    for secret in (env['order_id'], env['company_id']):
        assert secret not in code
        assert secret.encode() not in decoded
    # O banco guarda só o hash do código.
    stored = asyncio.run(env['db'].approval_links.find_one({}))
    assert stored['_id'] == core.token_hash(code) and code not in str(stored)
    order = asyncio.run(env['db'].orders.find_one({'id': env['order_id']}))
    assert code not in str(order)


def test_public_order_works_with_code(env):
    code = new_link(env)
    r = env['client'].get(f'/api/public/orders/{code}')
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['number'] == 1001 and body['total'] == 100
    assert 'company_id' not in body and 'id' not in body


def test_replaced_link_stops_working(env):
    old = new_link(env)
    new = new_link(env)
    assert env['client'].get(f'/api/public/orders/{old}').status_code in (404, 410)
    assert env['client'].get(f'/api/public/orders/{new}').status_code == 200


def test_unknown_and_legacy_jwt_links_rejected(env):
    assert env['client'].get('/api/public/orders/qualquer-coisa').status_code == 404
    legacy = jwt.encode({'scope': 'approval', 'company_id': env['company_id'], 'order_id': env['order_id'],
                         'exp': datetime.now(timezone.utc) + timedelta(days=1)},
                        os.environ['JWT_SECRET'], algorithm='HS256')
    assert env['client'].get(f'/api/public/orders/{legacy}').status_code == 404


def test_expired_link(env):
    code = new_link(env)
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    asyncio.run(env['db'].approval_links.update_one({'_id': core.token_hash(code)}, {'$set': {'expires_at': past}}))
    asyncio.run(env['db'].orders.update_one({'id': env['order_id']}, {'$set': {'approval_expires': past.isoformat()}}))
    r = env['client'].get(f'/api/public/orders/{code}')
    assert r.status_code == 410


def test_session_and_company_responses_have_no_secrets(env):
    for r in (env['client'].get('/api/auth/me', headers=env['headers']),
              env['client'].put('/api/company', headers=env['headers'], json={'name': 'Empresa Nova'})):
        assert r.status_code == 200, r.text
        text = r.text
        assert 'SEGREDO' not in text and 'payment_settings' not in text and 'logo_path' not in text
    me = env['client'].get('/api/auth/me', headers=env['headers']).json()
    assert me['company']['name'] == 'Empresa Nova' and me['company']['code'] == 'ABC123'


def reset_code(env, monkeypatch):
    codes = iter(['codigo-reset-um-' + 'a' * 30, 'codigo-reset-dois-' + 'b' * 30])
    monkeypatch.setattr(auth_routes, 'new_link_token', lambda: next(codes))
    assert env['client'].post('/api/auth/forgot-password', json={'email': 'admin@example.com'}).status_code == 200


def test_reset_link_is_single_use_and_opaque(env, monkeypatch):
    reset_code(env, monkeypatch)
    code = 'codigo-reset-um-' + 'a' * 30
    stored = asyncio.run(env['db'].password_resets.find_one({}))
    assert stored['_id'] == core.token_hash(code)
    r = env['client'].post('/api/auth/reset-password', json={'token': code, 'password': 'senha-nova-123'})
    assert r.status_code == 200, r.text
    again = env['client'].post('/api/auth/reset-password', json={'token': code, 'password': 'outra-senha-123'})
    assert again.status_code == 400
    login = env['client'].post('/api/auth/login', json={'email': 'admin@example.com', 'password': 'senha-nova-123'})
    assert login.status_code == 200, login.text


def test_new_reset_request_cancels_previous(env, monkeypatch):
    reset_code(env, monkeypatch)
    assert env['client'].post('/api/auth/forgot-password', json={'email': 'admin@example.com'}).status_code == 200
    first = env['client'].post('/api/auth/reset-password', json={'token': 'codigo-reset-um-' + 'a' * 30, 'password': 'senha-nova-123'})
    assert first.status_code == 400
    second = env['client'].post('/api/auth/reset-password', json={'token': 'codigo-reset-dois-' + 'b' * 30, 'password': 'senha-nova-123'})
    assert second.status_code == 200


def test_expired_reset_link(env, monkeypatch):
    reset_code(env, monkeypatch)
    past = datetime.now(timezone.utc) - timedelta(minutes=1)
    asyncio.run(env['db'].password_resets.update_many({}, {'$set': {'expires_at': past}}))
    r = env['client'].post('/api/auth/reset-password', json={'token': 'codigo-reset-um-' + 'a' * 30, 'password': 'senha-nova-123'})
    assert r.status_code == 400


def test_logs_hide_public_link_code():
    import server
    assert server.redact('/api/public/orders/abc123XYZ/decision') == '/api/public/orders/***/decision'
    assert server.redact('/api/orders/1') == '/api/orders/1'
