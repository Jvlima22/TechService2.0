"""Fase 1: limites de plano, rotina agendada e links públicos."""
import pytest

from core import Repo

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
