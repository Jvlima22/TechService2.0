# Desenvolvimento local e produção

## Arquitetura

- Frontend React local: `http://localhost:3000`
- API FastAPI local: `http://localhost:8001`
- Produção: `https://techserviceos.vercel.app`
- API em produção: `https://techserviceos.vercel.app/api`

> Não use `techservice-tgl.vercel.app`: esse endereço não pertence ao projeto e fica atrás do login da Vercel, então toda chamada à API falha (redirecionamento 302 para `vercel.com/sso-api`).

Em desenvolvimento o cliente HTTP do frontend usa `REACT_APP_BACKEND_URL` (arquivo `frontend/.env.development`, que aponta para a API local). Em produção ele usa o endereço relativo `/api`, do mesmo domínio do site, e ignora essa variável.

## Pré-requisitos locais

Crie `backend/.env` a partir das variáveis do projeto, sem versionar segredos. No mínimo, a API precisa de `MONGO_URL`, `DB_NAME` e `JWT_SECRET`. Copie o `MONGO_URL` atual das variáveis de ambiente do projeto `techservice` na Vercel: um cluster antigo (`cluster0.a4dedxb`) foi desativado e faz a API parar na subida com `The DNS query name does not exist`. Para CORS, use:

```env
CORS_ORIGINS=http://localhost:3000,https://techserviceos.vercel.app
```

## Iniciar a API

No primeiro terminal, na raiz do projeto:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn server:app --app-dir backend --host 127.0.0.1 --port 8001
```

A API pode ser verificada em:

```text
http://localhost:8001/api/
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

O deploy unificado usa a raiz do repositório na Vercel. O frontend é compilado em `frontend/build` e `api/index.py` expõe o FastAPI como função serverless. O cliente de produção chama `/api` no próprio domínio, por exemplo:

```text
https://techserviceos.vercel.app/api
```

Para publicar:

```powershell
vercel --prod
```

As variáveis de ambiente de produção devem ser configuradas no projeto `techservice` da Vercel, especialmente `MONGO_URL`, `DB_NAME`, `JWT_SECRET`, `CORS_ORIGINS` e as credenciais de e-mail/pagamentos.
