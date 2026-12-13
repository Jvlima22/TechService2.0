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

## Assistente de voz (Claude)

O botão de microfone no canto da tela aceita comandos falados ou digitados ("cadastre a cliente Maria, telefone...", "abra uma OS para a Maria", "mude a OS 12 para em execução"). A voz é transcrita pelo próprio navegador (Chrome, Edge, Safari) em pt-BR; o texto vai para `POST /api/assistant/command` (`backend/assistant.py`), que usa o Claude ou o Google Gemini para consultar e **preparar** a ação. Nada é alterado até o usuário tocar em **Confirmar**, que chama `POST /api/assistant/execute` com as mesmas regras e permissões das telas. Excluir cliente ou OS é só para administradores; técnicos podem cadastrar, editar e mudar status.

Variáveis (backend):

- `GEMINI_API_KEY`: opção **gratuita** (crie em aistudio.google.com). Modelo em `GEMINI_MODEL`, padrão `gemini-3.1-flash-lite`. O plano gratuito tem limite de requisições por minuto e por dia (veja no painel do AI Studio) e o Google pode usar os dados enviados para melhorar os produtos dele. Como o assistente envia nome, telefone e documento de clientes, avalie isso frente à LGPD antes de usar com dados reais.
- `ANTHROPIC_API_KEY`: opção paga com o Claude (`ASSISTANT_MODEL`, padrão `claude-haiku-4-5`, o mais barato). Os dados não são usados para treino.
- `ASSISTANT_PROVIDER`: vazio escolhe sozinho (empresas de demonstração usam o Gemini e as demais o Claude; se só houver uma chave, usa essa). Use `gemini` ou `claude` para forçar.
- `ASSISTANT_DAILY_LIMIT`: comandos por empresa por dia, padrão `200`.

Pelo menos uma das chaves é obrigatória; sem nenhuma o assistente responde que não está configurado.

Registros excluídos (pela tela ou pelo assistente) ficam guardados na coleção `deleted_records`. Testes: `pip install mongomock-motor pytest` e `pytest tests/test_assistant.py`.
## Testes

```powershell
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
```

Os testes usam um MongoDB em memória e não chamam serviços externos. Veja também `docs/IMPLANTACAO-FASES-0-1.md`.
