"""Webhooks de pagamento (Cakto e Asaas) só aceitam requisições autenticadas."""
import asyncio
import hashlib
import hmac
import json
import os
import sys
import time
import uuid
from pathlib import Path

import pytest

os.environ.setdefault('MONGO_URL', 'mongodb://localhost:27017')
os.environ.setdefault('DB_NAME', 'techservice_test')
os.environ.setdefault('JWT_SECRET', 'test-secret-with-at-least-32-bytes!!')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

import core  # noqa: E402

CAKTO_SECRET = 'b3f1a9c2-7b4d-4a8e-9f01-2c6d5b8a4e37'
ASAAS_TOKEN = 'token-asaas-de-teste-com-mais-de-32-caracteres-xyz'


@pytest.fixture
def env(monkeypatch):
    from mongomock_motor import AsyncMongoMockClient
    from fastapi.testclient import TestClient
    import server

    mock = AsyncMongoMockClient()
    monkeypatch.setattr(core, 'mongo_client', lambda: mock)
    monkeypatch.setitem(server._indexes, 'ready', True)
    monkeypatch.setenv('CAKTO_WEBHOOK_SECRET', CAKTO_SECRET)
    monkeypatch.setenv('ASAAS_WEBHOOK_TOKEN', ASAAS_TOKEN)
    db = mock[os.environ['DB_NAME']]
    company_id, order_id = str(uuid.uuid4()), str(uuid.uuid4())
    asyncio.run(db.companies.insert_one({'id': company_id, 'company_id': company_id, 'code': 'EMP001', 'name': 'Empresa', 'demo': True}))
    asyncio.run(db.users.insert_one({'id': 'u1', 'company_id': company_id, 'email': 'dono@example.com', 'role': 'admin', 'active': True}))
    asyncio.run(db.orders.insert_one({'id': order_id, 'company_id': company_id, 'number': 7, 'status': 'awaiting_payment'}))
    with TestClient(server.app) as client:
        yield {'client': client, 'db': db, 'company_id': company_id, 'order_id': order_id}


def cakto_body(secret=CAKTO_SECRET):
    return json.dumps({'secret': secret, 'event': 'purchase_approved',
                       'data': {'product': {'name': 'Plano Enterprise'}, 'customer': {'email': 'dono@example.com'}}}).encode()


def signed(body, secret=CAKTO_SECRET, ts=None):
    ts = str(ts if ts is not None else int(time.time()))
    sig = hmac.new(secret.encode(), ts.encode() + b'.' + body, hashlib.sha256).hexdigest()
    return {'X-Cakto-Signature': f'v1={sig}', 'X-Cakto-Timestamp': ts, 'Content-Type': 'application/json'}


def plan(env):
    return asyncio.run(env['db'].companies.find_one({'id': env['company_id']})).get('plan')


def test_cakto_valid_signature_activates_plan(env):
    body = cakto_body()
    r = env['client'].post('/api/payment/webhooks/cakto', content=body, headers=signed(body))
    assert r.status_code == 200, r.text
    assert plan(env) == 'enterprise'


def test_cakto_body_secret_without_signature_is_accepted(env):
    r = env['client'].post('/api/payment/webhooks/cakto', content=cakto_body(), headers={'Content-Type': 'application/json'})
    assert r.status_code == 200
    assert plan(env) == 'enterprise'


@pytest.mark.parametrize('case', ['no_auth', 'wrong_body_secret', 'wrong_signature', 'old_timestamp', 'tampered_body'])
def test_cakto_rejects_unauthenticated(env, case):
    body = cakto_body()
    if case == 'no_auth':
        body = json.dumps({'event': 'purchase_approved', 'data': {'customer': {'email': 'dono@example.com'}}}).encode()
        headers = {'Content-Type': 'application/json'}
    elif case == 'wrong_body_secret':
        body = cakto_body('segredo-errado')
        headers = {'Content-Type': 'application/json'}
    elif case == 'wrong_signature':
        headers = signed(body, secret='outro-segredo')
    elif case == 'old_timestamp':
        headers = signed(body, ts=int(time.time()) - 600)
    else:
        headers = signed(body)
        body = body.replace(b'Enterprise', b'Starter')
    r = env['client'].post('/api/payment/webhooks/cakto', content=body, headers=headers)
    assert r.status_code == 401
    assert plan(env) is None


def test_cakto_rejects_when_secret_not_configured(env, monkeypatch):
    monkeypatch.delenv('CAKTO_WEBHOOK_SECRET')
    r = env['client'].post('/api/payment/webhooks/cakto', content=cakto_body(), headers={'Content-Type': 'application/json'})
    assert r.status_code == 401
    assert plan(env) is None


def asaas_event(env):
    return {'event': 'PAYMENT_CONFIRMED', 'payment': {'id': 'pay_1', 'externalReference': f"TS_ORDER_{env['order_id']}"}}


def status(env):
    return asyncio.run(env['db'].orders.find_one({'id': env['order_id']}))['status']


def test_asaas_valid_token_confirms_payment(env, monkeypatch):
    # Com o token certo, o pagamento ainda é conferido na API do Asaas da empresa antes de valer.
    import asaas, orders
    asyncio.run(env['db'].companies.update_one({'id': env['company_id']}, {'$set': {'payment_settings': {'gateway_provider': 'asaas', 'gateway_api_key': '$aact_hmlg_teste'}}}))
    asyncio.run(env['db'].orders.update_one({'id': env['order_id']}, {'$set': {'total': 100.0, 'paid': 0, 'payments': [], 'version': 1}}))

    async def get_payment(self, payment_id):
        return {'id': payment_id, 'status': 'CONFIRMED', 'value': 100.0, 'externalReference': f"TS_ORDER_{env['order_id']}"}

    async def notify(*args, **kwargs):
        return None
    monkeypatch.setattr(asaas.AsaasClient, 'get_payment', get_payment)
    monkeypatch.setattr(orders, 'notify', notify)
    r = env['client'].post('/api/webhooks/asaas', json=asaas_event(env), headers={'asaas-access-token': ASAAS_TOKEN})
    assert r.status_code == 200, r.text
    assert r.json()['status'] == 'success'
    assert status(env) == 'paid'


@pytest.mark.parametrize('headers', [{}, {'asaas-access-token': 'errado'}, {'access_token': ASAAS_TOKEN}])
def test_asaas_rejects_unauthenticated(env, headers):
    r = env['client'].post('/api/webhooks/asaas', json=asaas_event(env), headers=headers)
    assert r.status_code == 401
    assert status(env) == 'awaiting_payment'


def test_asaas_rejects_when_token_not_configured(env, monkeypatch):
    monkeypatch.delenv('ASAAS_WEBHOOK_TOKEN')
    r = env['client'].post('/api/webhooks/asaas', json=asaas_event(env), headers={'asaas-access-token': ASAAS_TOKEN})
    assert r.status_code == 401


def test_webhook_logs_have_no_payload(env, caplog):
    import logging
    caplog.set_level(logging.INFO)
    body = cakto_body()
    env['client'].post('/api/payment/webhooks/cakto', content=body, headers=signed(body))
    env['client'].post('/api/webhooks/asaas', json=asaas_event(env), headers={'asaas-access-token': ASAAS_TOKEN})
    assert CAKTO_SECRET not in caplog.text
    assert 'dono@example.com' not in caplog.text
