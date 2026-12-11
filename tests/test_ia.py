"""Fase 2: recursos de IA com o modelo simulado (nenhuma chamada real à Anthropic)."""
import base64
import io
import json
from types import SimpleNamespace

import anthropic
import httpx
import pytest
from PIL import Image

import ai
import storage
from core import Repo
from templates import template


class FakeClaude:
    """Imita client.messages.create: devolve as respostas da fila e guarda o que recebeu."""

    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []
        self.messages = self

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        stop, payload = item if isinstance(item, tuple) else ('end_turn', item)
        content = [SimpleNamespace(type='thinking', thinking='')]
        if payload is not None:
            content.append(SimpleNamespace(type='text', text=json.dumps(payload, ensure_ascii=False)))
        return SimpleNamespace(stop_reason=stop, content=content, usage=SimpleNamespace(input_tokens=1200, output_tokens=300))

    def prompt(self, i=0):
        return '\n'.join(b['text'] for b in self.calls[i]['messages'][0]['content'] if b['type'] == 'text')


@pytest.fixture
def claude(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'chave-de-teste')
    fake = FakeClaude()
    monkeypatch.setattr(ai, '_client', fake)
    return fake


async def new_order(http, headers, item='iPhone 13 Pro', problem='Não carrega e esquenta perto do conector', status='diagnosis'):
    client = (await http.post('/api/clients', headers=headers, json={'name': 'Carla Souza', 'email': 'carla@cliente.com', 'phone': '11999990000'})).json()
    order = (await http.post('/api/orders', headers=headers, json={'client_id': client['id'], 'item': item, 'problem': problem, 'item_fields': {'brand': 'Apple'}})).json()
    if status != 'open':
        await http.post(f"/api/orders/{order['id']}/status", headers=headers, json={'status': 'diagnosis'})
    return order


async def approved_history(http, headers, session):
    """Uma OS antiga com orçamento aprovado: é dela que sai o histórico de preços."""
    old = await new_order(http, headers, item='iPhone 12', problem='Não carrega')
    await http.put(f"/api/orders/{old['id']}/quote", headers=headers, json={'diagnosis': 'Conector de carga oxidado', 'quote': [{'description': 'Troca do conector de carga', 'quantity': 1, 'unit_price': 180}, {'description': 'Limpeza química da placa', 'quantity': 1, 'unit_price': 90}]})
    await Repo({'company_id': session['company']['id']}).update('orders', {'id': old['id']}, {'status': 'delivered'})


async def usage(http, headers):
    return (await http.get('/api/ai/usage', headers=headers)).json()


async def test_sem_chave_a_ia_fica_desligada(http, company, monkeypatch):
    _, headers = company
    monkeypatch.delenv('ANTHROPIC_API_KEY', raising=False)
    order = await new_order(http, headers)
    r = await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)
    assert r.status_code == 503
    assert (await usage(http, headers))['configured'] is False
    assert (await http.get('/api/integrations', headers=headers)).json()['ai'] is False


async def test_sugestao_de_orcamento_usa_so_precos_do_historico(http, company, claude):
    session, headers = company
    await approved_history(http, headers, session)
    order = await new_order(http, headers)
    claude.responses.append({
        'diagnosis': 'Provável falha no conector de carga; confirmar com medição de corrente.',
        'lines': [
            {'description': 'Troca do conector de carga', 'quantity': 1, 'unit_price': 180, 'price_source': 'historico'},
            {'description': 'Bateria nova', 'quantity': 1, 'unit_price': 350, 'price_source': 'historico'},
            {'description': 'Película', 'quantity': 1, 'unit_price': 40, 'price_source': 'sem_referencia'},
        ],
        'checks': ['Medir corrente de carga com amperímetro USB'],
        'missing_info': [],
        'confidence': 'media',
    })
    r = await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)
    assert r.status_code == 200, r.text
    lines = r.json()['lines']
    assert lines[0] == {'description': 'Troca do conector de carga', 'quantity': 1, 'unit_price': 180, 'price_source': 'historico'}
    # Preço que não existe no histórico é zerado, mesmo que o modelo diga que veio dele.
    assert lines[1]['unit_price'] == 0 and lines[1]['price_source'] == 'sem_referencia'
    assert lines[2]['unit_price'] == 0

    call = claude.calls[0]
    prompt = claude.prompt()
    assert call['model'] == 'claude-haiku-5-5'
    assert call['output_config']['format']['type'] == 'json_schema'
    assert 'Troca do conector de carga | preço mediano R$ 180,00' in prompt
    for private in ('Carla', 'carla@cliente.com', '11999990000'):
        assert private not in prompt

    # A sugestão não altera a OS: o técnico ainda precisa revisar e salvar.
    detail = (await http.get(f"/api/orders/{order['id']}", headers=headers)).json()
    assert detail['order']['diagnosis'] == '' and detail['order']['quote'] == []
    assert any(h['action'] == 'ai_quote_suggested' for h in detail['history'])
    u = await usage(http, headers)
    assert u['used'] == 1 and u['features'] == {'quote': 1}


async def test_sugestao_envia_fotos_reduzidas(http, company, claude, monkeypatch):
    session, headers = company
    order = await new_order(http, headers)
    big = io.BytesIO()
    Image.new('RGB', (4000, 3000), (200, 30, 30)).save(big, 'PNG')
    await Repo({'company_id': session['company']['id']}).insert('attachments', {'order_id': order['id'], 'storage_path': 'x.png', 'storage_backend': 's3', 'name': 'placa.png', 'content_type': 'image/png', 'is_deleted': False})

    async def fake_load(backend, path):
        return big.getvalue()
    monkeypatch.setattr(storage, 'load', fake_load)
    claude.responses.append({'diagnosis': 'Teste', 'lines': [], 'checks': [], 'missing_info': [], 'confidence': 'baixa'})
    assert (await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)).status_code == 200
    image = claude.calls[0]['messages'][0]['content'][0]
    assert image['type'] == 'image' and image['source']['media_type'] == 'image/jpeg'
    assert max(Image.open(io.BytesIO(base64.b64decode(image['source']['data']))).size) == 1568


async def test_sugestao_fora_do_diagnostico_e_recusada(http, company, claude):
    _, headers = company
    order = await new_order(http, headers, status='open')
    assert (await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)).status_code == 409
    assert claude.calls == []


async def test_cota_mensal_do_plano(http, company, claude):
    session, headers = company
    await Repo({'company_id': session['company']['id']}).update('companies', {}, {'plan': 'starter'})
    order = await new_order(http, headers)
    await ai.db.ai_usage.insert_one({'company_id': session['company']['id'], 'id': ai.current_month(), 'actions': 100, 'features': {}})
    r = await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)
    assert r.status_code == 402 and '100 ações' in r.json()['detail']
    assert claude.calls == []
    assert (await http.get('/api/auth/me', headers=headers)).json()['company']['ai_actions_limit'] == 100


async def test_falhas_da_ia_nao_consomem_cota(http, company, claude):
    _, headers = company
    order = await new_order(http, headers)
    claude.responses += [
        anthropic.APIConnectionError(request=httpx.Request('POST', 'https://api.anthropic.com/v1/messages')),
        ('refusal', None),
        ('max_tokens', None),
    ]
    assert (await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)).status_code == 502
    assert (await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)).status_code == 422
    assert (await http.post(f"/api/orders/{order['id']}/ai/quote", headers=headers)).status_code == 502
    assert (await usage(http, headers))['used'] == 0


async def test_preencher_os_por_texto(http, company, claude):
    _, headers = company
    claude.responses.append({'item': 'Samsung Galaxy S21', 'fields': {'brand': 'Samsung', 'model': 'S21', 'serial': 'R58N12345', 'accessories': ''}, 'problem': 'Tela trincada após queda'})
    r = await http.post('/api/ai/extract-item', headers=headers, data={'text': 'cliente trouxe s21 samsung serie R58N12345 tela trincou na queda'})
    assert r.status_code == 200, r.text
    assert r.json() == {'item': 'Samsung Galaxy S21', 'item_fields': {'brand': 'Samsung', 'model': 'S21', 'serial': 'R58N12345'}, 'problem': 'Tela trincada após queda'}
    schema = claude.calls[0]['output_config']['format']['schema']
    assert set(schema['properties']['fields']['properties']) == {'brand', 'model', 'serial', 'accessories'}


async def test_preencher_os_exige_foto_ou_texto(http, company, claude):
    _, headers = company
    assert (await http.post('/api/ai/extract-item', headers=headers, data={'text': ''})).status_code == 422
    assert claude.calls == []


def test_campos_extraidos_sao_validados_pelo_template():
    fields = template('automotive')['fields']
    clean = ai.clean_fields({'plate': 'ABC1D23', 'mileage': '45.000', 'fuel': 'Querosene', 'model': ''}, fields)
    assert clean == {'plate': 'ABC1D23', 'mileage': '45000'}


async def approval_token(http, headers, order):
    await http.put(f"/api/orders/{order['id']}/quote", headers=headers, json={'diagnosis': 'Conector de carga com oxidação', 'quote': [{'description': 'Troca do conector', 'quantity': 1, 'unit_price': 180}]})
    url = (await http.post(f"/api/orders/{order['id']}/approval-link", headers=headers)).json()['approval_url']
    return url.rsplit('/p/', 1)[1]


async def test_explicacao_para_o_cliente_grupo_ia(http, company, claude, monkeypatch):
    _, headers = company
    monkeypatch.setattr(ai, 'variant_for', lambda order_id: 'ia')
    order = await new_order(http, headers)
    token = await approval_token(http, headers, order)
    claude.responses.append({'explanation': 'A entrada do carregador está oxidada e não conduz energia. Vamos trocar essa peça.'})
    first = (await http.get(f'/api/public/orders/{token}/explanation')).json()
    again = (await http.get(f'/api/public/orders/{token}/explanation')).json()
    assert first == again == {'explanation': 'A entrada do carregador está oxidada e não conduz energia. Vamos trocar essa peça.'}
    assert len(claude.calls) == 1  # a segunda visita usa o texto guardado
    assert 'Carla' not in claude.prompt()

    await http.post(f'/api/public/orders/{token}/decision', json={'decision': 'approved', 'name': 'Carla Souza', 'payment_method': 'in_store'})
    report = (await http.get('/api/ai/explanation-report', headers=headers)).json()
    assert report['ia'] == {'approved': 1, 'rejected': 0, 'answered': 1, 'approval_rate': 1.0}
    assert report['controle']['answered'] == 0 and report['enough_data'] is False


async def test_explicacao_grupo_controle_e_desligada(http, company, claude, monkeypatch):
    _, headers = company
    monkeypatch.setattr(ai, 'variant_for', lambda order_id: 'controle')
    order = await new_order(http, headers)
    token = await approval_token(http, headers, order)
    assert (await http.get(f'/api/public/orders/{token}/explanation')).json() == {'explanation': None}
    assert claude.calls == []
    detail = (await http.get(f"/api/orders/{order['id']}", headers=headers)).json()['order']
    assert detail['ai_explanation']['variant'] == 'controle'

    monkeypatch.setattr(ai, 'variant_for', lambda order_id: 'ia')
    assert (await http.put('/api/ai/settings', headers=headers, json={'customer_explanation': False})).status_code == 200
    other = await new_order(http, headers, item='Moto G')
    other_token = await approval_token(http, headers, other)
    assert (await http.get(f'/api/public/orders/{other_token}/explanation')).json() == {'explanation': None}
    assert claude.calls == []


async def test_explicacao_nao_quebra_a_pagina_quando_a_ia_falha(http, company, claude, monkeypatch):
    _, headers = company
    monkeypatch.setattr(ai, 'variant_for', lambda order_id: 'ia')
    order = await new_order(http, headers)
    token = await approval_token(http, headers, order)
    claude.responses.append(anthropic.APIConnectionError(request=httpx.Request('POST', 'https://api.anthropic.com/v1/messages')))
    r = await http.get(f'/api/public/orders/{token}/explanation')
    assert r.status_code == 200 and r.json() == {'explanation': None}
    assert (await http.get(f'/api/public/orders/{token}')).status_code == 200


def test_avaliacao_compara_sugestao_com_orcamento_real():
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location('avaliar_ia', Path(__file__).resolve().parent.parent / 'backend' / 'scripts' / 'avaliar_ia.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    real = {'quote': [{'description': 'Troca do conector de carga', 'quantity': 1, 'unit_price': 180}, {'description': 'Limpeza da placa', 'quantity': 1, 'unit_price': 90}], 'total': 270}
    suggestion = {'lines': [{'description': 'Substituição do conector de carga', 'quantity': 1, 'unit_price': 180}, {'description': 'Película', 'quantity': 1, 'unit_price': 0}], 'confidence': 'media'}
    result = module.compare(real, suggestion)
    assert (result['itens_encontrados'], result['precos_certos'], result['itens_a_mais'], result['total_ate_15pct']) == (1, 1, 1, False)
