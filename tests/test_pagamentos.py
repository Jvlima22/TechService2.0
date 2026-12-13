"""Fase 0: pagamentos online por empresa, webhooks verificados e dados sensíveis fora do navegador."""
import pytest

import asaas
from core import Repo

SANDBOX_KEY = '$aact_hmlg_chave_da_oficina'
WEBHOOK_TOKEN = 'token-do-webhook-asaas-com-mais-de-32-caracteres'


async def configure_asaas(http, headers, **extra):
    r = await http.put('/api/payment-settings', headers=headers, json={'gateway_provider': 'asaas', 'gateway_auth_method': 'token', 'gateway_api_key': SANDBOX_KEY})
    assert r.status_code == 200, r.text
    if extra:
        company = await Repo({'company_id': (await http.get('/api/auth/me', headers=headers)).json()['company']['id']}).one('companies')
        await Repo({'company_id': company['id']}).update('companies', {}, {'payment_settings': {**company['payment_settings'], **extra}})


async def order_awaiting_approval(http, headers, total=250.0):
    client = (await http.post('/api/clients', headers=headers, json={'name': 'Bruno Cliente', 'email': 'bruno@exemplo.com', 'phone': '+5511999990000', 'document': '123.456.789-09'})).json()
    order = (await http.post('/api/orders', headers=headers, json={'client_id': client['id'], 'item': 'Notebook Dell', 'problem': 'Não liga'})).json()
    assert (await http.post(f"/api/orders/{order['id']}/status", headers=headers, json={'status': 'diagnosis'})).status_code == 200
    r = await http.put(f"/api/orders/{order['id']}/quote", headers=headers, json={'diagnosis': 'Fonte queimada', 'quote': [{'description': 'Troca da fonte', 'quantity': 1, 'unit_price': total}]})
    assert r.status_code == 200, r.text
    r = await http.post(f"/api/orders/{order['id']}/approval-link", headers=headers)
    assert r.status_code == 200, r.text
    return order['id'], r.json()['approval_url'].rsplit('/p/', 1)[1]


def fake_asaas(monkeypatch, payment_status='CONFIRMED', reference=None, value=250.0):
    calls = []

    async def create_customer(self, **kwargs):
        calls.append(('customer', self.api_key, kwargs))
        return {'id': 'cus_1'}

    async def create_payment(self, **kwargs):
        calls.append(('payment', self.api_key, kwargs))
        return {'id': 'pay_1', 'invoiceUrl': 'https://sandbox.asaas.com/i/pay_1'}

    async def get_payment(self, payment_id):
        calls.append(('get', self.api_key, payment_id))
        return {'id': payment_id, 'status': payment_status, 'value': value, 'externalReference': reference}

    monkeypatch.setattr(asaas.AsaasClient, 'create_customer', create_customer)
    monkeypatch.setattr(asaas.AsaasClient, 'create_payment', create_payment)
    monkeypatch.setattr(asaas.AsaasClient, 'get_payment', get_payment)
    return calls


def test_ambiente_asaas_pelo_prefixo_da_chave():
    assert asaas.base_url('$aact_hmlg_abc') == asaas.SANDBOX_URL
    assert asaas.base_url('$aact_prod_abc') == asaas.PRODUCTION_URL


async def test_sessao_nao_envia_chave_do_gateway_ao_navegador(http, company):
    _, headers = company
    await configure_asaas(http, headers)
    me = (await http.get('/api/auth/me', headers=headers)).json()
    assert 'payment_settings' not in me['company']
    assert SANDBOX_KEY not in str(me)


async def test_sem_asaas_nao_oferece_pagamento_online(http, company):
    _, headers = company
    _, token = await order_awaiting_approval(http, headers)
    assert (await http.get(f'/api/public/orders/{token}')).json()['online_payment'] is False
    r = await http.post(f'/api/public/orders/{token}/decision', json={'decision': 'approved', 'name': 'Bruno Cliente', 'payment_method': 'online'})
    assert r.status_code == 422


async def test_pagamento_online_usa_a_conta_asaas_da_empresa(http, company, monkeypatch):
    _, headers = company
    await configure_asaas(http, headers)
    calls = fake_asaas(monkeypatch)
    order_id, token = await order_awaiting_approval(http, headers)
    assert (await http.get(f'/api/public/orders/{token}')).json()['online_payment'] is True
    r = await http.post(f'/api/public/orders/{token}/decision', json={'decision': 'approved', 'name': 'Bruno Cliente', 'payment_method': 'online'})
    assert r.status_code == 200, r.text
    assert r.json()['checkoutUrl'] == 'https://sandbox.asaas.com/i/pay_1'
    assert r.json()['status'] == 'awaiting_payment'
    assert {c[1] for c in calls} == {SANDBOX_KEY}
    payment = [c for c in calls if c[0] == 'payment'][0][2]
    assert payment['value'] == 250.0 and payment['order_id'] == order_id
    assert [c for c in calls if c[0] == 'customer'][0][2]['document'] == '123.456.789-09'


async def asaas_event(http, order_id, payment_id='pay_1', headers=None):
    body = {'event': 'PAYMENT_CONFIRMED', 'payment': {'id': payment_id, 'status': 'CONFIRMED', 'value': 999999, 'externalReference': f'TS_ORDER_{order_id}'}}
    return await http.post('/api/webhooks/asaas', json=body, headers={'asaas-access-token': WEBHOOK_TOKEN} if headers is None else headers)


async def order_awaiting_payment(http, headers, monkeypatch):
    monkeypatch.setenv('ASAAS_WEBHOOK_TOKEN', WEBHOOK_TOKEN)
    await configure_asaas(http, headers)
    fake_asaas(monkeypatch)
    order_id, token = await order_awaiting_approval(http, headers)
    await http.post(f'/api/public/orders/{token}/decision', json={'decision': 'approved', 'name': 'Bruno Cliente', 'payment_method': 'online'})
    return order_id


async def test_webhook_forjado_nao_marca_os_como_paga(http, company, monkeypatch):
    _, headers = company
    order_id = await order_awaiting_payment(http, headers, monkeypatch)
    fake_asaas(monkeypatch, payment_status='PENDING', reference=f'TS_ORDER_{order_id}')
    r = await asaas_event(http, order_id)
    assert r.json()['status'] == 'ignored'
    order = (await http.get(f'/api/orders/{order_id}', headers=headers)).json()['order']
    assert order['status'] == 'awaiting_payment' and order['paid'] == 0


async def test_webhook_com_cobranca_de_outra_os_e_ignorado(http, company, monkeypatch):
    _, headers = company
    order_id = await order_awaiting_payment(http, headers, monkeypatch)
    fake_asaas(monkeypatch, reference='TS_ORDER_outra-os')
    assert (await asaas_event(http, order_id)).json()['status'] == 'ignored'


async def test_webhook_confirmado_registra_pagamento_uma_vez(http, company, monkeypatch):
    _, headers = company
    order_id = await order_awaiting_payment(http, headers, monkeypatch)
    fake_asaas(monkeypatch, reference=f'TS_ORDER_{order_id}', value=250.0)
    assert (await asaas_event(http, order_id)).json()['status'] == 'success'
    assert (await asaas_event(http, order_id)).json()['status'] == 'duplicate'
    order = (await http.get(f'/api/orders/{order_id}', headers=headers)).json()['order']
    assert order['status'] == 'paid'
    # O valor vem da consulta ao Asaas, nunca do corpo do webhook (que dizia 999999).
    assert order['paid'] == 250.0 and len(order['payments']) == 1


async def test_webhook_exige_o_token_antes_de_consultar_o_asaas(http, company, monkeypatch):
    _, headers = company
    order_id = await order_awaiting_payment(http, headers, monkeypatch)
    calls = fake_asaas(monkeypatch, reference=f'TS_ORDER_{order_id}')
    assert (await asaas_event(http, order_id, headers={'asaas-access-token': 'errado'})).status_code == 401
    assert (await asaas_event(http, order_id, headers={})).status_code == 401
    assert not [c for c in calls if c[0] == 'get']
    assert (await asaas_event(http, order_id)).json()['status'] == 'success'


async def cakto(http, secret, email='ana@exemplo.com', event='purchase_approved'):
    return await http.post('/api/payment/webhooks/cakto', json={'secret': secret, 'event': event, 'data': {'customer': {'email': email}, 'product': {'name': 'TechService Enterprise'}}})


async def test_cakto_recusa_sem_segredo_configurado(http, company):
    assert (await cakto(http, 'qualquer')).status_code == 401


async def test_cakto_recusa_segredo_errado_e_ativa_com_o_certo(http, company, monkeypatch):
    _, headers = company
    monkeypatch.setenv('CAKTO_WEBHOOK_SECRET', 'segredo-cakto')
    assert (await cakto(http, 'errado')).status_code == 401
    assert (await http.get('/api/payment/subscription', headers=headers)).json()['plan_id'] == 'pro'
    assert (await cakto(http, 'segredo-cakto')).json()['status'] == 'success'
    assert (await http.get('/api/payment/subscription', headers=headers)).json()['plan_id'] == 'enterprise'


async def test_cakto_nao_ativa_plano_pelo_email_de_tecnico(http, company, monkeypatch):
    _, headers = company
    monkeypatch.setenv('CAKTO_WEBHOOK_SECRET', 'segredo-cakto')
    await http.post('/api/users', headers=headers, json={'name': 'Téc Um', 'email': 'tec@exemplo.com', 'password': 'senha-forte-1', 'role': 'technician'})
    assert (await cakto(http, 'segredo-cakto', email='tec@exemplo.com')).json()['status'] == 'ignored'
