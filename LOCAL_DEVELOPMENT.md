# Desenvolvimento local e produção

## Arquitetura

- Frontend React local: `http://localhost:3000`
- API FastAPI local: `http://localhost:8000`
- Produção: frontend e API no mesmo domínio (`/api`)

O cliente HTTP do frontend usa `REACT_APP_BACKEND_URL`. O arquivo `.env.development` aponta para a API local; em produção o valor fica vazio e o frontend chama `/api` no próprio domínio, o que permite trocar de domínio sem recompilar.

## Pré-requisitos locais

Crie `backend/.env` a partir de `.env.example`, sem versionar segredos. No mínimo, a API precisa de `MONGO_URL`, `DB_NAME` e `JWT_SECRET`. Para CORS, use:

```env
CORS_ORIGINS=http://localhost:3000,https://techservice-tgl.vercel.app
```

## Iniciar a API

No primeiro terminal, na raiz do projeto:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn server:app --app-dir backend --host 127.0.0.1 --port 8000
```

A API pode ser verificada em:

```text
http://localhost:8000/api/
```

## Iniciar o frontend

No segundo terminal:

```powershell
cd frontend
npm install --legacy-peer-deps
npm start
```

A aplicação abrirá em:

```text
http://localhost:3000
```

## Produção

O deploy unificado usa a raiz do repositório na Vercel. O frontend é compilado em `frontend/build` e `api/index.py` expõe o FastAPI como função serverless. Para publicar:

```powershell
vercel --prod
```

As variáveis de ambiente de produção devem ser configuradas no projeto `techservice` da Vercel, especialmente `MONGO_URL`, `DB_NAME`, `JWT_SECRET`, `CORS_ORIGINS` e as credenciais de e-mail/pagamentos.

## Testes

```powershell
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
```

Os testes usam um MongoDB em memória e não chamam serviços externos. Veja também `docs/IMPLANTACAO-FASES-0-1.md`.

## Modo demonstração (sem banco e sem Vercel)

Para testar o sistema sem configurar nada, com dados de exemplo em memória:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
python backend/scripts/demo_local.py
```

Abre `http://localhost:8000`. Login: `demo@exemplo.com.br`, senha `demo12345`.

- Use Python 3.12: a versão do `pymongo` fixada no projeto não tem pacote pronto para 3.13 no Windows.
- Precisa do Node 18 ou mais novo; na primeira vez o script instala e compila a interface (alguns minutos). Depois de mudar o frontend, rode com `--rebuild`.
- Tudo fica em memória e some ao fechar. E-mail, WhatsApp, pagamentos online e assinaturas ficam desligados, mesmo que o `backend/.env` tenha chaves reais.
- A IA é simulada (respostas fixas marcadas com `[Simulação]`). Para usar o Claude de verdade, defina a chave antes de rodar: `$env:ANTHROPIC_API_KEY="..."` no PowerShell. Cada uso gera custo na sua conta Anthropic.
- Na demonstração toda OS mostra a explicação ao cliente; em produção é metade (teste A/B).
