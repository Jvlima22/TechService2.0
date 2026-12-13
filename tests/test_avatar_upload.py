"""Envio da foto de perfil em "Meu perfil" e conexão do Mongo por event loop.

Roda sem MongoDB real: o banco é o mongomock-motor e os arquivos ficam num
dicionário no lugar do GridFS.
"""
import asyncio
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
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

import core  # noqa: E402
import storage  # noqa: E402

PNG = b'\x89PNG\r\n\x1a\n' + b'\0' * 64
JPG = b'\xff\xd8\xff\xe0' + b'\0' * 64


def test_import_does_not_create_mongo_client():
    # Criar o cliente na importação prendia o Motor a um loop que a Vercel não usa.
    import server  # noqa: F401
    assert len(core._clients) == 0


def test_one_client_per_event_loop():
    async def get():
        return core.mongo_client()

    loop_a, loop_b = asyncio.new_event_loop(), asyncio.new_event_loop()
    try:
        a1 = loop_a.run_until_complete(get())
        a2 = loop_a.run_until_complete(get())
        b1 = loop_b.run_until_complete(get())
        assert a1 is a2
        assert a1 is not b1
        assert a1.io_loop is loop_a and b1.io_loop is loop_b
    finally:
        core.close_clients()
        loop_a.close()
        loop_b.close()


@pytest.fixture
def app_client(monkeypatch):
    from mongomock_motor import AsyncMongoMockClient
    from fastapi.testclient import TestClient
    import server

    mock = AsyncMongoMockClient()
    monkeypatch.setattr(core, 'mongo_client', lambda: mock)
    files = {}

    async def put_object(path, data, mime):
        files[path] = (data, mime)
        return path

    async def get_object(path):
        if path not in files:
            raise FileNotFoundError(path)
        return files[path][0]

    async def remove_object(path):
        files.pop(path, None)

    monkeypatch.setattr(storage, 'put_object', put_object)
    monkeypatch.setattr(storage, 'get_object', get_object)
    monkeypatch.setattr(storage, 'remove_object', remove_object)
    monkeypatch.setitem(server._indexes, 'ready', True)

    company_id = str(uuid.uuid4())
    db = mock[os.environ['DB_NAME']]

    def make_user(role):
        user = {'id': str(uuid.uuid4()), 'company_id': company_id, 'name': f'Pessoa {role}',
                'email': f'{role}-{uuid.uuid4().hex[:6]}@example.com', 'role': role, 'active': True}
        asyncio.run(db.users.insert_one(dict(user)))
        token = jwt.encode({'sub': user['id'], 'company_id': company_id, 'scope': 'session',
                            'exp': datetime.now(timezone.utc) + timedelta(hours=1)},
                           os.environ['JWT_SECRET'], algorithm='HS256')
        return user, {'Authorization': f'Bearer {token}'}

    asyncio.run(db.companies.insert_one({'id': company_id, 'company_id': company_id, 'name': 'Empresa'}))
    with TestClient(server.app) as client:
        yield client, make_user, db, files


@pytest.mark.parametrize('role', ['admin', 'technician'])
def test_upload_and_download_own_avatar(app_client, role):
    client, make_user, db, files = app_client
    user, headers = make_user(role)
    r = client.post('/api/profile/avatar', headers=headers, files={'file': ('foto.png', PNG, 'image/png')})
    assert r.status_code == 200, r.text
    assert r.json()['profile_image_url'].startswith('/api/profile/avatar?v=')

    r = client.get('/api/profile/avatar', headers=headers)
    assert r.status_code == 200
    assert r.content == PNG
    assert r.headers['content-type'] == 'image/png'

    company = asyncio.run(db.companies.find_one({'company_id': user['company_id']}))
    # Só a foto do administrador vira o logo da empresa.
    assert bool(company.get('logo_path')) == (role == 'admin')


def test_replacing_avatar_removes_previous_file(app_client):
    client, make_user, db, files = app_client
    user, headers = make_user('admin')
    assert client.post('/api/profile/avatar', headers=headers, files={'file': ('a.png', PNG, 'image/png')}).status_code == 200
    assert client.post('/api/profile/avatar', headers=headers, files={'file': ('b.jpg', JPG, 'image/jpeg')}).status_code == 200
    mine = [p for p in files if user['id'] in p]
    assert mine == [f"profiles/{user['company_id']}/{user['id']}.jpg"]


@pytest.mark.parametrize('name,data,mime', [
    ('doc.pdf', b'%PDF-1.4', 'application/pdf'),
    ('falsa.png', b'nao e imagem', 'image/png'),
    ('grande.jpg', b'\xff\xd8\xff' + b'\0' * (4 * 1024 * 1024), 'image/jpeg'),
])
def test_rejects_invalid_images(app_client, name, data, mime):
    client, make_user, db, files = app_client
    _, headers = make_user('technician')
    r = client.post('/api/profile/avatar', headers=headers, files={'file': (name, data, mime)})
    assert r.status_code == 422
    assert isinstance(r.json()['detail'], str)
    assert not files


def test_requires_login(app_client):
    client, *_ = app_client
    r = client.post('/api/profile/avatar', files={'file': ('foto.png', PNG, 'image/png')})
    assert r.status_code == 401


def test_storage_failure_is_logged_and_returns_503(app_client, monkeypatch, caplog):
    client, make_user, db, files = app_client
    _, headers = make_user('admin')

    async def broken(path, data, mime):
        raise RuntimeError('falha simulada do GridFS')

    monkeypatch.setattr(storage, 'put_object', broken)
    r = client.post('/api/profile/avatar', headers=headers, files={'file': ('foto.png', PNG, 'image/png')})
    assert r.status_code == 503
    assert 'falha simulada do GridFS' in caplog.text
