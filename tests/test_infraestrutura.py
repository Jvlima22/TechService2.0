"""Fase 1: limites de plano, rotina agendada, links públicos e armazenamento S3."""
import boto3
import pytest
from moto import mock_aws

import storage
from core import Repo

PNG = b'\x89PNG\r\n\x1a\n' + b'0' * 64


async def set_plan(session, plan):
    await Repo({'company_id': session['company']['id']}).update('companies', {}, {'plan': plan})


async def test_limite_de_usuarios_do_plano(http, company):
    session, headers = company
    await set_plan(session, 'starter')
    first = await http.post('/api/users', headers=headers, json={'name': 'Téc Um', 'email': 'um@exemplo.com', 'password': 'senha-forte-1', 'role': 'technician'})
    assert first.status_code == 200
    second = await http.post('/api/users', headers=headers, json={'name': 'Téc Dois', 'email': 'dois@exemplo.com', 'password': 'senha-forte-1', 'role': 'technician'})
    assert second.status_code == 422 and 'até 2 usuários' in second.json()['detail']


async def test_limite_de_campos_personalizados_do_plano(http, company):
    session, headers = company
    await set_plan(session, 'starter')
    for i in range(3):
        assert (await http.post('/api/company/custom-fields', headers=headers, json={'name': f'Campo {i}', 'type': 'text'})).status_code == 200
    assert (await http.post('/api/company/custom-fields', headers=headers, json={'name': 'Campo 3', 'type': 'text'})).status_code == 422
    assert (await http.get('/api/auth/me', headers=headers)).json()['company']['custom_fields_limit'] == 3


async def test_link_de_aprovacao_usa_dominio_da_requisicao_sem_app_url(http, company, monkeypatch):
    _, headers = company
    monkeypatch.delenv('APP_URL')
    monkeypatch.delenv('FRONTEND_URL', raising=False)
    client = (await http.post('/api/clients', headers=headers, json={'name': 'Carla'})).json()
    order = (await http.post('/api/orders', headers=headers, json={'client_id': client['id'], 'item': 'Celular', 'problem': 'Tela quebrada'})).json()
    await http.post(f"/api/orders/{order['id']}/status", headers=headers, json={'status': 'diagnosis'})
    await http.put(f"/api/orders/{order['id']}/quote", headers=headers, json={'diagnosis': 'Trocar tela', 'quote': [{'description': 'Tela', 'quantity': 1, 'unit_price': 300}]})
    r = await http.post(f"/api/orders/{order['id']}/approval-link", headers=headers)
    assert r.status_code == 200 and r.json()['approval_url'].startswith('http://test/p/')


async def test_rotina_agendada_exige_segredo(http, db, monkeypatch):
    assert (await http.get('/api/cron/notifications')).status_code == 503
    monkeypatch.setenv('CRON_SECRET', 'segredo-cron')
    assert (await http.get('/api/cron/notifications', headers={'Authorization': 'Bearer errado'})).status_code == 401
    assert (await http.get('/api/cron/notifications', headers={'Authorization': 'Bearer segredo-cron'})).status_code == 200


async def test_rotina_agendada_expira_orcamento_vencido(http, company, monkeypatch):
    session, headers = company
    monkeypatch.setenv('CRON_SECRET', 'segredo-cron')
    client = (await http.post('/api/clients', headers=headers, json={'name': 'Davi'})).json()
    order = (await http.post('/api/orders', headers=headers, json={'client_id': client['id'], 'item': 'TV', 'problem': 'Sem imagem'})).json()
    await Repo({'company_id': session['company']['id']}).update('orders', {'id': order['id']}, {'status': 'awaiting', 'approval_expires': '2000-01-01T00:00:00+00:00'})
    assert (await http.get('/api/cron/notifications', headers={'Authorization': 'Bearer segredo-cron'})).status_code == 200
    stored = await Repo({'company_id': session['company']['id']}).one('orders', {'id': order['id']})
    assert stored['status'] == 'diagnosis'


@pytest.fixture
def s3(monkeypatch):
    with mock_aws():
        monkeypatch.setenv('S3_BUCKET', 'techservice-teste')
        monkeypatch.setenv('S3_REGION', 'us-east-1')
        monkeypatch.setenv('S3_ACCESS_KEY_ID', 'teste')
        monkeypatch.setenv('S3_SECRET_ACCESS_KEY', 'teste')
        boto3.client('s3', region_name='us-east-1').create_bucket(Bucket='techservice-teste')
        storage.reset_backends()
        yield
        storage.reset_backends()


async def test_foto_da_os_vai_para_o_s3_e_volta(http, company, s3):
    _, headers = company
    client = (await http.post('/api/clients', headers=headers, json={'name': 'Eva'})).json()
    order = (await http.post('/api/orders', headers=headers, json={'client_id': client['id'], 'item': 'Tablet', 'problem': 'Bateria'})).json()
    r = await http.post(f"/api/orders/{order['id']}/attachments", headers=headers, files={'file': ('foto.png', PNG, 'image/png')})
    assert r.status_code == 200, r.text
    assert r.json()['storage_backend'] == 's3'
    download = await http.get(f"/api/attachments/{r.json()['id']}", headers=headers)
    assert download.status_code == 200 and download.content == PNG


async def test_foto_antiga_continua_lida_do_emergent(http, company, s3, monkeypatch):
    session, headers = company
    reads = []

    async def legacy_get(self, path):
        reads.append(path)
        return PNG

    monkeypatch.setattr(storage.EmergentStorage, 'get', legacy_get)
    record = await Repo({'company_id': session['company']['id']}).insert('attachments', {'order_id': 'x', 'storage_path': 'antigo/foto.png', 'name': 'foto.png', 'content_type': 'image/png', 'size': len(PNG), 'is_deleted': False})
    r = await http.get(f"/api/attachments/{record['id']}", headers=headers)
    assert r.status_code == 200 and reads == ['antigo/foto.png']


async def test_sem_armazenamento_configurado_upload_falha_com_mensagem(http, company):
    _, headers = company
    storage.reset_backends()
    client = (await http.post('/api/clients', headers=headers, json={'name': 'Fábio'})).json()
    order = (await http.post('/api/orders', headers=headers, json={'client_id': client['id'], 'item': 'Som', 'problem': 'Chiado'})).json()
    r = await http.post(f"/api/orders/{order['id']}/attachments", headers=headers, files={'file': ('foto.png', PNG, 'image/png')})
    assert r.status_code == 503
