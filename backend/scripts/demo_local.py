"""Roda o TechService no seu computador para testar, sem banco, sem Vercel e sem tocar em produção.

- Banco de dados em memória (some ao fechar), já com uma empresa de demonstração.
- Fotos guardadas em memória.
- E-mail, WhatsApp, pagamentos online e assinaturas desligados, mesmo que o backend/.env tenha chaves reais.
- IA simulada (respostas fixas, marcadas como simulação). Com ANTHROPIC_API_KEY definida, usa o Claude de verdade.

Uso, na raiz do projeto (Windows, macOS ou Linux), depois de instalar as dependências:

    python backend/scripts/demo_local.py

Abre http://localhost:8000 no navegador. Login: demo@exemplo.com.br / demo12345
Opções: --porta 8001, --sem-navegador, --rebuild (recompila a interface).
"""
import argparse
import asyncio
import json
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / 'frontend' / 'build'
EMAIL, PASSWORD = 'demo@exemplo.com.br', 'demo12345'

# Valores definidos antes de importar o backend: o load_dotenv não sobrescreve variáveis já existentes,
# então nenhuma chave real do backend/.env de envio, pagamento ou armazenamento entra em ação.
SAFE_ENV = {
    'MONGO_URL': 'mongodb://memoria', 'DB_NAME': 'demo', 'JWT_SECRET': 'segredo-local-de-demonstracao-com-mais-de-32-caracteres',
    'CORS_ORIGINS': 'http://localhost:3000',
    'RESEND_API_KEY': '', 'RESEND_FROM_EMAIL': '', 'TWILIO_ACCOUNT_SID': '', 'TWILIO_AUTH_TOKEN': '', 'TWILIO_WHATSAPP_FROM': '', 'TWILIO_CONTENT_SID': '',
    'ASAAS_API_URL': '', 'ASAAS_API_KEY': '', 'ASAAS_WEBHOOK_TOKEN': '', 'CAKTO_WEBHOOK_SECRET': '', 'MERCADOPAGO_CLIENT_ID': '', 'MERCADOPAGO_CLIENT_SECRET': '', 'STRIPE_CLIENT_ID': '', 'STRIPE_CLIENT_SECRET': '',
    'EMERGENT_LLM_KEY': '', 'CRON_SECRET': 'demo',
}


def build_frontend(force):
    if (BUILD / 'index.html').exists() and not force:
        return
    npm, node = shutil.which('npm'), shutil.which('node')
    if not npm or not node:
        sys.exit('Node.js não encontrado. Instale o Node 18 ou mais novo (nodejs.org) e rode de novo.')
    frontend = ROOT / 'frontend'
    env = {**os.environ, 'REACT_APP_BACKEND_URL': '', 'DISABLE_ESLINT_PLUGIN': 'true', 'CI': 'false'}
    if not (frontend / 'node_modules').exists():
        print('Instalando dependências da interface (só na primeira vez, alguns minutos)...')
        subprocess.run([npm, 'install', '--legacy-peer-deps'], cwd=frontend, check=True)
    print('Compilando a interface...')
    subprocess.run([node, str(frontend / 'node_modules' / '@craco' / 'craco' / 'dist' / 'bin' / 'craco.js'), 'build'], cwd=frontend, env=env, check=True)


class MemoryStorage:
    """Substitui o GridFS (que o banco em memória não tem) por um dicionário."""

    def __init__(self):
        self.files = {}

    async def put_object(self, path, data, mime):
        self.files[path] = data
        return path

    async def get_object(self, path):
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path]

    async def remove_object(self, path):
        self.files.pop(path, None)


SIMULATED = {
    'ajuda técnicos': {
        'diagnosis': '[Simulação] Conector de carga com oxidação nos pinos, compatível com o defeito relatado. Confirmar com medição de corrente antes da troca.',
        'lines': [
            {'description': 'Troca do conector de carga', 'quantity': 1, 'unit_price': 180, 'price_source': 'historico'},
            {'description': 'Limpeza química da placa', 'quantity': 1, 'unit_price': 90, 'price_source': 'historico'},
            {'description': 'Vedação contra umidade', 'quantity': 1, 'unit_price': 0, 'price_source': 'sem_referencia'},
        ],
        'checks': ['Medir a corrente de carga com amperímetro USB', 'Inspecionar o conector com lupa'],
        'missing_info': ['O aparelho teve contato com líquido?'],
        'confidence': 'media',
    },
    'preenche o formulário': {'item': 'Samsung Galaxy S21 (simulação)', 'fields': {'brand': 'Samsung', 'model': 'SM-G991B', 'serial': 'R58N12AB34C', 'accessories': ''}, 'problem': ''},
    'explica a um cliente': {'explanation': '[Simulação] A peça onde você conecta o carregador está oxidada, por isso o aparelho não carrega direito.\n\nVamos trocar essa peça e limpar a placa. Assim ele volta a carregar normalmente.'},
}


class SimulatedClaude:
    """Mesma interface de client.messages.create; devolve respostas fixas por recurso."""

    def __init__(self):
        self.messages = self

    async def create(self, **kwargs):
        await asyncio.sleep(1.5)
        payload = next(v for k, v in SIMULATED.items() if k in kwargs['system'])
        return SimpleNamespace(stop_reason='end_turn', usage=SimpleNamespace(input_tokens=0, output_tokens=0),
                               content=[SimpleNamespace(type='text', text=json.dumps(payload, ensure_ascii=False))])


async def seed(core):
    from auth_routes import create_company
    from models import Register
    from seed import seed_demo
    user = await create_company(Register(name='Rafael Silva', company_name='TechFix Assistência', email=EMAIL, password=PASSWORD, niche='assistance'), demo=True)
    await seed_demo(user)
    # Orçamentos já aprovados com itens detalhados: é deste histórico que a sugestão de orçamento tira os preços.
    repo = core.Repo(user)
    client = (await repo.find('clients', limit=1))[0]
    history = [
        ('iPhone 12', 'Não carrega', [('Troca do conector de carga', 180), ('Limpeza química da placa', 90)]),
        ('Samsung Galaxy A54', 'Tela quebrada', [('Troca de tela (frontal completo)', 650)]),
        ('iPhone 11', 'Bateria viciada', [('Troca de bateria', 290), ('Mão de obra', 60)]),
    ]
    for item, problem, lines in history:
        quote = [{'description': d, 'quantity': 1, 'unit_price': p} for d, p in lines]
        total = sum(p for _, p in lines)
        await repo.insert('orders', {'number': await repo.counter(), 'client_id': client['id'], 'client_name': client['name'], 'item': item, 'item_fields': {}, 'custom_values': {},
                                     'problem': problem, 'diagnosis': 'Serviço realizado.', 'quote': quote, 'total': total, 'paid': total, 'payments': [], 'status': 'delivered',
                                     'priority': 'normal', 'technician_id': user['id'], 'technician_name': user['name'], 'due_date': '', 'version': 1, 'updated_at': core.now()})


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--porta', type=int, default=8000)
    parser.add_argument('--sem-navegador', action='store_true')
    parser.add_argument('--rebuild', action='store_true')
    args = parser.parse_args()

    os.environ.update(SAFE_ENV)
    os.environ['APP_URL'] = f'http://localhost:{args.porta}'
    build_frontend(args.rebuild)
    sys.path.insert(0, str(ROOT / 'backend'))

    try:
        from mongomock_motor import AsyncMongoMockClient
    except ImportError:
        sys.exit('Falta o mongomock-motor. Rode: pip install -r requirements.txt -r requirements-dev.txt')
    import core
    mock = AsyncMongoMockClient()
    core.mongo_client = lambda: mock  # core.db resolve o banco por aqui a cada uso
    import storage
    memory = MemoryStorage()
    storage.put_object, storage.get_object, storage.remove_object = memory.put_object, memory.get_object, memory.remove_object
    import ai
    import server

    real_ai = ai.configured()
    if not real_ai:
        os.environ['ANTHROPIC_API_KEY'] = 'simulada'
        ai._client = SimulatedClaude()
    ai.variant_for = lambda order_id: 'ia'  # na demonstração toda OS mostra a explicação ao cliente

    app = server.app
    original = app.router.lifespan_context

    @asynccontextmanager
    async def lifespan(a):
        async with original(a):
            await seed(core)
            yield
    app.router.lifespan_context = lifespan

    from fastapi.responses import FileResponse
    from fastapi.staticfiles import StaticFiles
    app.mount('/static', StaticFiles(directory=BUILD / 'static'), name='static')

    @app.get('/{path:path}', include_in_schema=False)
    async def spa(path: str):
        target = (BUILD / path).resolve()
        return FileResponse(target if path and target.is_file() and BUILD.resolve() in target.parents else BUILD / 'index.html')

    url = f'http://localhost:{args.porta}'
    print(f"\nTechService rodando em {url}")
    print(f"Login: {EMAIL}  Senha: {PASSWORD}")
    print('IA: ' + ('Claude real (ANTHROPIC_API_KEY encontrada; cada uso gera custo na sua conta Anthropic)' if real_ai else 'SIMULADA (respostas fixas, marcadas com [Simulação])'))
    print('Dados em memória: tudo some ao fechar. Ctrl+C para encerrar.\n')
    if not args.sem_navegador:
        threading.Timer(2.0, webbrowser.open, [url]).start()
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=args.porta, log_level='warning')


if __name__ == '__main__':
    main()
