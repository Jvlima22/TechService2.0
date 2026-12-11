"""Ambiente de teste: banco MongoDB em memória (mongomock-motor) e nenhuma chamada externa real."""
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio

os.environ.setdefault('MONGO_URL', 'mongodb://localhost:27017')
os.environ.setdefault('DB_NAME', 'techservice_test')
os.environ.setdefault('JWT_SECRET', 'segredo-de-teste-com-mais-de-32-caracteres')
os.environ['APP_URL'] = 'https://app.exemplo.com.br'
for name in ('S3_BUCKET', 'EMERGENT_LLM_KEY', 'STORAGE_BACKEND', 'CAKTO_WEBHOOK_SECRET', 'CRON_SECRET', 'WEBHOOK_CRON_SECRET', 'RESEND_API_KEY', 'TWILIO_ACCOUNT_SID', 'ANTHROPIC_API_KEY', 'AI_MODEL'):
    os.environ.pop(name, None)

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

from mongomock_motor import AsyncMongoMockClient  # noqa: E402

import core  # noqa: E402

core.client = AsyncMongoMockClient()
core.db = core.client[os.environ['DB_NAME']]

import server  # noqa: E402,F401  (importa as rotas já com o banco em memória)
from httpx import ASGITransport, AsyncClient  # noqa: E402


@pytest_asyncio.fixture
async def db():
    for name in await core.db.list_collection_names():
        await core.db.drop_collection(name)
    yield core.db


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
