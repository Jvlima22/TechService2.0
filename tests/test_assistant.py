"""Testes do assistente de voz e das novas rotas de editar/excluir.

Rodam sem MongoDB real (mongomock-motor) e sem chamar a API do Claude (cliente simulado):
    pip install -r requirements.txt mongomock-motor pytest
    pytest tests/test_assistant.py
"""
import asyncio
import json
import os
import sys
from pathlib import Path
from types import SimpleNamespace

# Mesmos valores dos outros testes: quem é importado primeiro define o ambiente de todos.
os.environ.setdefault('MONGO_URL', 'mongodb://localhost:27017')
os.environ.setdefault('DB_NAME', 'techservice_test')
os.environ.setdefault('JWT_SECRET', 'test-secret-with-at-least-32-bytes!!')
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'backend'))

import pytest
from fastapi import BackgroundTasks, HTTPException
from mongomock_motor import AsyncMongoMockClient
import core, data_routes, notifications, orders, assistant
from models import AssistantCommand, AssistantExecute, OrderUpdate

A, B = 'company-a', 'company-b'
ADMIN = {'id': 'admin-a', 'name': 'Ana', 'company_id': A, 'role': 'admin'}
TECH = {'id': 'tech-a', 'name': 'Tiago', 'company_id': A, 'role': 'technician'}
ADMIN_B = {'id': 'admin-b', 'name': 'Bia', 'company_id': B, 'role': 'admin'}

def run(coro): return asyncio.run(coro)

@pytest.fixture(autouse=True)
def database(monkeypatch):
    db = AsyncMongoMockClient()['test']
    for module in (core, data_routes, notifications, assistant): monkeypatch.setattr(module, 'db', db)
    async def seed():
        for cid in (A, B):
            await db.companies.insert_one({'id': cid, 'company_id': cid, 'name': f'Empresa {cid}', 'niche': 'assistance', 'custom_fields': [], 'counter': 0})
        for u in (ADMIN, TECH, ADMIN_B): await db.users.insert_one({**u, 'active': True})
        await db.clients.insert_one({'id': 'maria', 'company_id': A, 'name': 'Maria Souza', 'email': '', 'phone': '11999990000', 'document': '', 'notes': '', 'whatsapp_consent': False, 'created_at': '2026-01-01'})
        await db.clients.insert_one({'id': 'joao-b', 'company_id': B, 'name': 'João da Empresa B', 'email': '', 'phone': '', 'document': '', 'notes': '', 'whatsapp_consent': False, 'created_at': '2026-01-01'})
    run(seed())
    return db

async def tool(name, args, p):
    repo = core.Repo(p); actions = []
    out = await assistant.run_tool(name, args, p, repo, await repo.one('companies'), actions)
    return out, actions

def execute(token, p): return run(assistant.execute(AssistantExecute(token=token), BackgroundTasks(), p))

def new_order(p=ADMIN, client_id='maria'):
    out, actions = run(tool('criar_ordem', {'client_id': client_id, 'item': 'Notebook Dell', 'problem': 'Não liga'}, p))
    execute(actions[0]['token'], p)
    return run(core.Repo(p).find('orders'))[0]

def test_create_client_only_after_confirmation(database):
    out, actions = run(tool('criar_cliente', {'name': 'Carlos Lima', 'phone': '11 98888-7777'}, TECH))
    assert out['status'] == 'aguardando_confirmacao_do_usuario'
    assert run(database.clients.count_documents({'name': 'Carlos Lima'})) == 0
    result = execute(actions[0]['token'], TECH)
    assert result['ok'] and result['link'] == '/clients'
    client = run(database.clients.find_one({'name': 'Carlos Lima'}))
    assert client['company_id'] == A and client['phone'] == '11 98888-7777'
    audit = run(database.audit.find_one({'action': 'client_created'}))
    assert audit['actor'] == 'Tiago (assistente)'

def test_token_is_single_use(database):
    _, actions = run(tool('criar_cliente', {'name': 'Carlos Lima'}, ADMIN))
    execute(actions[0]['token'], ADMIN)
    with pytest.raises(HTTPException) as e: execute(actions[0]['token'], ADMIN)
    assert e.value.status_code == 409

def test_token_bound_to_user_and_company():
    _, actions = run(tool('criar_cliente', {'name': 'Carlos Lima'}, ADMIN))
    for other in (TECH, ADMIN_B):
        with pytest.raises(HTTPException) as e: execute(actions[0]['token'], other)
        assert e.value.status_code == 403

def test_edit_client_keeps_other_fields(database):
    out, actions = run(tool('editar_cliente', {'client_id': 'maria', 'email': 'maria@exemplo.com'}, TECH))
    assert actions[0]['details'] == ['E-mail: — → maria@exemplo.com']
    execute(actions[0]['token'], TECH)
    client = run(database.clients.find_one({'id': 'maria'}))
    assert client['email'] == 'maria@exemplo.com' and client['phone'] == '11999990000'

def test_invalid_data_is_reported_to_claude():
    with pytest.raises(Exception) as e: run(tool('criar_cliente', {'name': 'Ana', 'email': 'não-é-email'}, ADMIN))
    assert 'email' in assistant.validation_message(e.value)

def test_technician_cannot_delete():
    with pytest.raises(HTTPException) as e: run(tool('excluir_cliente', {'client_id': 'maria'}, TECH))
    assert e.value.status_code == 403
    order = new_order()
    with pytest.raises(HTTPException) as e: run(tool('excluir_ordem', {'order_id': order['id']}, TECH))
    assert e.value.status_code == 403
    # As rotas DELETE usam Depends(require('delete')); é essa dependência que barra o técnico no HTTP.
    with pytest.raises(HTTPException) as e: run(core.require('delete')(TECH))
    assert e.value.status_code == 403
    assert run(core.require('delete')(ADMIN)) == ADMIN

def test_admin_deletes_client_with_backup(database):
    _, actions = run(tool('excluir_cliente', {'client_id': 'maria'}, ADMIN))
    assert actions[0]['danger']
    execute(actions[0]['token'], ADMIN)
    assert run(database.clients.find_one({'id': 'maria'})) is None
    backup = run(database.deleted_records.find_one({'collection': 'clients'}))
    assert backup['record']['name'] == 'Maria Souza' and backup['deleted_by'] == ADMIN['id']

def test_client_with_orders_cannot_be_deleted():
    new_order()
    out, actions = run(tool('excluir_cliente', {'client_id': 'maria'}, ADMIN))
    assert 'erro' in out and not actions
    with pytest.raises(HTTPException) as e: run(data_routes.delete_client('maria', ADMIN))
    assert e.value.status_code == 409

def test_admin_deletes_order_and_pending_notifications(database):
    order = new_order()
    for state in ('pending', 'delivered'): run(database.notifications.insert_one({'id': state, 'company_id': A, 'order_id': order['id'], 'state': state}))
    _, actions = run(tool('excluir_ordem', {'order_id': order['id']}, ADMIN))
    execute(actions[0]['token'], ADMIN)
    assert run(database.orders.find_one({'id': order['id']})) is None
    assert run(database.deleted_records.count_documents({'collection': 'orders'})) == 1
    assert run(database.notifications.find_one({'id': 'pending'})) is None
    assert run(database.notifications.find_one({'id': 'delivered'})) is not None

def test_paid_order_cannot_be_deleted(database):
    order = new_order()
    run(database.orders.update_one({'id': order['id']}, {'$set': {'paid': 50}}))
    out, actions = run(tool('excluir_ordem', {'order_id': order['id']}, ADMIN))
    assert 'erro' in out and not actions

def test_update_order_partial_and_technician_name(database):
    order = new_order()
    _, actions = run(tool('editar_ordem', {'order_id': order['id'], 'priority': 'urgent', 'technician_id': 'tech-a'}, TECH))
    assert 'Prioridade: Urgente' in actions[0]['details'] and 'Responsável: Tiago' in actions[0]['details']
    execute(actions[0]['token'], TECH)
    saved = run(database.orders.find_one({'id': order['id']}))
    assert saved['priority'] == 'urgent' and saved['technician_name'] == 'Tiago' and saved['item'] == 'Notebook Dell' and saved['version'] == 2

def test_cancelled_order_cannot_be_edited(database):
    order = new_order()
    run(database.orders.update_one({'id': order['id']}, {'$set': {'status': 'cancelled'}}))
    with pytest.raises(HTTPException) as e: run(orders.update_order(order['id'], OrderUpdate(item='Outro'), ADMIN))
    assert e.value.status_code == 409

def test_status_rules():
    order = new_order()
    out, actions = run(tool('alterar_status', {'order_id': order['id'], 'status': 'completed'}, ADMIN))
    assert 'Próximos status possíveis' in out['erro'] and not actions
    out, actions = run(tool('alterar_status', {'order_id': order['id'], 'status': 'cancelled'}, ADMIN))
    assert 'motivo' in out['erro']
    out, actions = run(tool('alterar_status', {'order_id': order['id'], 'status': 'cancelled', 'reason': 'Cliente desistiu'}, ADMIN))
    assert actions[0]['danger']
    result = execute(actions[0]['token'], ADMIN)
    assert result['link'] == f"/orders/{order['id']}"

def test_search_is_scoped_to_company():
    out, _ = run(tool('buscar_clientes', {'termo': 'joão'}, ADMIN))
    assert out['total'] == 0
    out, _ = run(tool('buscar_clientes', {'termo': 'joão'}, ADMIN_B))
    assert out['total'] == 1
    with pytest.raises(HTTPException) as e: run(tool('criar_ordem', {'client_id': 'joao-b', 'item': 'TV', 'problem': 'Sem imagem'}, ADMIN))
    assert e.value.status_code == 404

def test_order_search_by_number():
    order = new_order()
    n = order['number']
    for term in (str(n), f'#{n}', f'OS {n}', f'os nº {n}', f'O.S. {n}', f'ordem de serviço {n}', f'OS número {n}'):
        out, _ = run(tool('buscar_ordens', {'termo': term}, TECH))
        assert out['total'] == 1 and out['ordens'][0]['id'] == order['id'], term
    out, _ = run(tool('buscar_ordens', {'termo': f'OS {n}9'}, TECH))
    assert out['total'] == 0

class FakeClaude:
    """Devolve as respostas na ordem e guarda as requisições recebidas."""
    def __init__(self, *responses): self.responses = list(responses); self.calls = []; self.messages = self
    async def create(self, **kwargs): self.calls.append({**kwargs, 'messages': list(kwargs['messages'])}); return self.responses.pop(0)

def block(**kw): return SimpleNamespace(**kw)

@pytest.fixture
def claude_only(monkeypatch):
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'test'); monkeypatch.delenv('GEMINI_API_KEY', raising=False); monkeypatch.delenv('ASSISTANT_PROVIDER', raising=False)

def test_command_loop_returns_reply_and_pending_action(monkeypatch, database, claude_only):
    fake = FakeClaude(
        SimpleNamespace(stop_reason='tool_use', content=[block(type='tool_use', id='t1', name='buscar_clientes', input={'termo': 'maria'})]),
        SimpleNamespace(stop_reason='tool_use', content=[block(type='tool_use', id='t2', name='editar_cliente', input={'client_id': 'maria', 'phone': '11 90000-1111'})]),
        SimpleNamespace(stop_reason='end_turn', content=[block(type='text', text='Vou trocar o telefone da Maria. Confirme abaixo.')]),
    )
    monkeypatch.setattr(assistant, 'anthropic_client', lambda: fake)
    result = run(assistant.command(AssistantCommand(messages=[{'role': 'user', 'content': 'troca o telefone da maria para 11 90000-1111'}]), TECH))
    assert result['reply'].startswith('Vou trocar') and result['actions'][0]['kind'] == 'update_client'
    assert fake.calls[0]['model'] == 'claude-haiku-4-5'
    assert 'Maria Souza' in fake.calls[1]['messages'][-1]['content'][0]['content']
    assert run(database.clients.find_one({'id': 'maria'}))['phone'] == '11999990000'  # nada muda sem confirmar

def test_command_reports_forbidden_tool_to_claude(monkeypatch, claude_only):
    fake = FakeClaude(
        SimpleNamespace(stop_reason='tool_use', content=[block(type='tool_use', id='t1', name='excluir_cliente', input={'client_id': 'maria'})]),
        SimpleNamespace(stop_reason='end_turn', content=[block(type='text', text='Só administradores podem excluir clientes.')]),
    )
    monkeypatch.setattr(assistant, 'anthropic_client', lambda: fake)
    result = run(assistant.command(AssistantCommand(messages=[{'role': 'user', 'content': 'exclui a maria'}]), TECH))
    assert result['actions'] == []
    tool_result = fake.calls[1]['messages'][-1]['content'][0]
    assert tool_result['is_error'] and 'permissão' in tool_result['content']

def test_daily_limit(monkeypatch):
    monkeypatch.setattr(assistant, 'DAILY_LIMIT', 1)
    run(assistant.consume_quota(ADMIN))
    with pytest.raises(HTTPException) as e: run(assistant.consume_quota(ADMIN))
    assert e.value.status_code == 429
    run(assistant.consume_quota(ADMIN_B))  # outra empresa tem a própria cota

def test_provider_choice(monkeypatch):
    for k in ('ANTHROPIC_API_KEY', 'GEMINI_API_KEY', 'ASSISTANT_PROVIDER'): monkeypatch.delenv(k, raising=False)
    with pytest.raises(HTTPException) as e: assistant.pick_provider({})
    assert e.value.status_code == 503 and 'GEMINI_API_KEY' in e.value.detail
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    assert assistant.pick_provider({}) == 'gemini'  # só a chave gratuita
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'a')
    assert assistant.pick_provider({}) == 'claude'
    assert assistant.pick_provider({'demo': True}) == 'gemini'  # demonstração usa o gratuito
    monkeypatch.setenv('ASSISTANT_PROVIDER', 'gemini')
    assert assistant.pick_provider({}) == 'gemini'
    monkeypatch.setenv('ASSISTANT_PROVIDER', 'claude'); monkeypatch.delenv('ANTHROPIC_API_KEY')
    with pytest.raises(HTTPException): assistant.pick_provider({})  # forçado sem chave não cai para outro

def test_gemini_tools_use_supported_schema():
    declarations = {d['name']: d for d in assistant.GEMINI_TOOLS[0]['functionDeclarations']}
    assert 'parameters' not in declarations['listar_equipe']
    assert 'additionalProperties' not in json.dumps(assistant.GEMINI_TOOLS)
    assert declarations['criar_ordem']['parameters']['required'] == ['client_id', 'item', 'problem']

def test_gemini_loop(monkeypatch, database):
    monkeypatch.setenv('GEMINI_API_KEY', 'g'); monkeypatch.setenv('ASSISTANT_PROVIDER', 'gemini')
    model_turn = {'role': 'model', 'parts': [{'functionCall': {'id': 'c1', 'name': 'buscar_clientes', 'args': {'termo': 'maria'}}, 'thoughtSignature': 'sig'}]}
    replies = [
        {'candidates': [{'content': model_turn}]},
        {'candidates': [{'content': {'role': 'model', 'parts': [{'functionCall': {'id': 'c2', 'name': 'criar_ordem', 'args': {'client_id': 'maria', 'item': 'Notebook', 'problem': 'Tela quebrada'}}}]}}]},
        {'candidates': [{'content': {'role': 'model', 'parts': [{'text': 'pensando', 'thought': True}, {'text': 'Preparei a OS da Maria. Confirme abaixo.'}]}}]},
    ]
    bodies = []
    async def fake_generate(body): bodies.append(json.loads(json.dumps(body))); return replies.pop(0)
    monkeypatch.setattr(assistant, 'gemini_generate', fake_generate)
    result = run(assistant.command(AssistantCommand(messages=[{'role': 'user', 'content': 'abre uma OS pra maria, notebook com tela quebrada'}]), TECH))
    assert result['provider'] == 'gemini' and result['reply'] == 'Preparei a OS da Maria. Confirme abaixo.'
    assert result['actions'][0]['kind'] == 'create_order'
    second = bodies[1]['contents']
    assert second[1] == model_turn  # turno do modelo devolvido sem alteração
    answer = second[2]['parts'][0]['functionResponse']
    assert second[2]['role'] == 'user' and answer['id'] == 'c1' and answer['response']['clientes'][0]['nome'] == 'Maria Souza'
    assert run(database.orders.count_documents({})) == 0  # nada muda sem confirmar

def test_gemini_rate_limit_message(monkeypatch):
    monkeypatch.setenv('GEMINI_API_KEY', 'g')
    class Response:
        def __init__(self, status, body): self.status_code = status; self.body = body; self.text = str(body)
        def json(self): return self.body
    def client_returning(*responses):
        calls = []
        class Client:
            def __init__(self, **kw): pass
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def post(self, *a, **kw): calls.append(1); return responses[len(calls) - 1]
        return Client, calls
    slept = []
    async def fake_sleep(s): slept.append(s)
    monkeypatch.setattr(assistant.asyncio, 'sleep', fake_sleep)
    limited = Response(429, {'error': {'details': [{'@type': 'type.googleapis.com/google.rpc.RetryInfo', 'retryDelay': '7s'}]}})
    # 429 curto: espera o tempo sugerido e tenta de novo
    Client, calls = client_returning(limited, Response(200, {'ok': True}))
    monkeypatch.setattr(assistant.httpx, 'AsyncClient', Client)
    assert run(assistant.gemini_generate({})) == {'ok': True} and slept == [7.0] and len(calls) == 2
    # 429 de novo: mensagem clara, sem terceira tentativa
    Client, calls = client_returning(limited, limited)
    monkeypatch.setattr(assistant.httpx, 'AsyncClient', Client)
    with pytest.raises(HTTPException) as e: run(assistant.gemini_generate({}))
    assert e.value.status_code == 429 and 'gratuito' in e.value.detail and len(calls) == 2
    # cota diária (espera longa): falha na hora, sem prender a requisição
    Client, calls = client_returning(Response(429, {'error': {'details': [{'retryDelay': '3600s'}]}}))
    monkeypatch.setattr(assistant.httpx, 'AsyncClient', Client)
    with pytest.raises(HTTPException): run(assistant.gemini_generate({}))
    assert len(calls) == 1
