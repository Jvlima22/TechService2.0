"""Ambiente de teste: banco MongoDB em memória (mongomock-motor) e nenhuma chamada externa real."""
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio

os.environ.setdefault('MONGO_URL', 'mongodb://localhost:27017')
os.environ.setdefault('DB_NAME', 'techservice_test')
os.environ.setdefault('JWT_SECRET', 'test-secret-with-at-least-32-bytes!!')
os.environ.setdefault('APP_URL', 'https://app.example.com')
for name in ('S3_BUCKET', 'EMERGENT_LLM_KEY', 'STORAGE_BACKEND', 'CAKTO_WEBHOOK_SECRET', 'CRON_SECRET', 'WEBHOOK_CRON_SECRET', 'RESEND_API_KEY', 'TWILIO_ACCOUNT_SID', 'ANTHROPIC_API_KEY', 'AI_MODEL'):
    os.environ.pop(name, None)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import core  # noqa: E402
import server  # noqa: E402,F401
from httpx import ASGITransport, AsyncClient  # noqa: E402


@pytest_asyncio.fixture
async def db(monkeypatch):
    # core.db resolve o cliente na hora do uso (core.mongo_client); aqui ele vira um banco em memória novo por teste.
    mock = AsyncMongoMockClient()
    monkeypatch.setattr(core, 'mongo_client', lambda: mock)
    monkeypatch.setattr(server, 'ensure_indexes', _no_indexes, raising=False)
    yield core.db


async def _no_indexes():
    return None


@pytest_asyncio.fixture
async def http(db):
    async with AsyncClient(transport=ASGITransport(app=server.app), base_url='http://test') as client:
        yield client


@pytest_asyncio.fixture
async def company(http):
    """Empresa com administrador logado; devolve (sessão, cabeçalhos)."""
    r = await http.post('/api/auth/register', json={'name': 'Ana Dona', 'company_name': 'Oficina Teste', 'email': 'ana@exemplo.com', 'password': 'senha-forte-1', 'niche': 'assistance'})
    assert r.status_code == 200, r.text
    session = r.json()
    return session, {'Authorization': f"Bearer {session['token']}"}


@pytest.fixture
def anyio_backend():
    return 'asyncio'
