import logging
import os
import re
from contextlib import asynccontextmanager
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.cors import CORSMiddleware
from core import db, close_clients
from auth_routes import router as auth_router
from orders import router as orders_router
from data_routes import router as data_router
from notifications import router as notifications_router
from storage import router as storage_router
from payment_routes import router as payment_router
from webhooks import router as webhooks_router
from assistant import router as assistant_router
from ai import router as ai_router

logging.basicConfig(level=logging.INFO)

# Índices criados na primeira requisição, não na subida. Na Vercel uma falha
# na subida derruba a API inteira ("Application startup failed"); aqui uma
# falha só é registrada e tentada de novo depois de um minuto.
_indexes={'ready':False,'next_try':0.0}
async def ensure_indexes():
    import time
    if _indexes['ready'] or time.monotonic()<_indexes['next_try']:return
    try:
        for col in ['companies','users','clients','orders','items','templates','notifications','audit','attachments','services','deleted_records','ai_usage','ai_suggestions']:
            await db[col].create_index([('company_id',1),('id',1)],unique=True)
        # Assistente: tokens de ação usados e contagem diária somem sozinhos.
        await db.assistant_actions.create_index('expires_at',expireAfterSeconds=0)
        await db.assistant_usage.create_index('expires_at',expireAfterSeconds=0)
        await db.users.create_index([('company_id',1),('email',1)],unique=True)
        await db.companies.create_index('code',unique=True)
        await db.orders.create_index([('company_id',1),('number',1)],unique=True)
        await db.notifications.create_index([('company_id',1),('state',1),('next_attempt',1)])
        await db.cron_runs.create_index('run_id',unique=True)
        await db.auth_limits.create_index('expires_at',expireAfterSeconds=0)
        # Códigos de link (orçamento e nova senha) somem sozinhos depois do prazo.
        await db.approval_links.create_index('purge_at',expireAfterSeconds=0)
        await db.approval_links.create_index([('company_id',1),('order_id',1)])
        await db.password_resets.create_index('purge_at',expireAfterSeconds=0)
        await db.password_resets.create_index([('company_id',1),('user_id',1)])
        from storage import init_storage
        await init_storage()
        _indexes['ready']=True
    except Exception:
        _indexes['next_try']=time.monotonic()+60
        logging.exception('Falha ao criar índices do MongoDB; nova tentativa em 1 minuto')

@asynccontextmanager
async def lifespan(app):
    yield
    close_clients()

app=FastAPI(title='Tech Service API',lifespan=lifespan)
# Em produção o frontend e a API ficam no mesmo domínio, então CORS só importa em desenvolvimento ou com domínios separados.
cors_origins = os.environ.get('CORS_ORIGINS', 'http://localhost:3000').split(',')
app.add_middleware(CORSMiddleware,allow_origins=[origin.strip() for origin in cors_origins if origin.strip()],allow_credentials=False,allow_methods=['GET','POST','PUT','DELETE','OPTIONS'],allow_headers=['Authorization','Content-Type'])

@app.middleware('http')
async def auth_rate_limit(request:Request,call_next):
    if request.url.path.startswith('/api/'):await ensure_indexes()
    if request.url.path in ['/api/auth/login','/api/auth/demo','/api/auth/register'] and request.method=='POST':
        from datetime import datetime,timezone,timedelta
        import hashlib
        current=datetime.now(timezone.utc);ip=request.client.host if request.client else 'unknown'
        key=hashlib.sha256(f"{ip}:{request.url.path}:{int(current.timestamp())//60}".encode()).hexdigest()
        result=await db.auth_limits.find_one_and_update({'_id':key},{'$inc':{'count':1},'$setOnInsert':{'expires_at':current+timedelta(minutes=2)}},upsert=True,return_document=True)
        if result['count']>30:return JSONResponse({'detail':'Muitas tentativas. Aguarde um minuto.'},status_code=429)
    return await call_next(request)

# Tira dos logs o código dos links públicos de orçamento.
def redact(path):
    return re.sub(r'^(/api/public/orders/)[^/]+',r'\1***',path)

# Registra nos logs da Vercel toda resposta de erro da API (sem corpo, token
# ou dados do usuário), para diagnosticar falhas que o navegador só mostra
# como um número.
@app.middleware('http')
async def log_api_errors(request:Request,call_next):
    response=await call_next(request)
    if request.url.path.startswith('/api/') and response.status_code>=400:
        logging.warning('API %s %s -> %s',request.method,redact(request.url.path),response.status_code)
    return response

@app.get('/api/')
async def health():return {'status':'ok','app':'Tech Service'}
for router in [auth_router,orders_router,data_router,notifications_router,storage_router,payment_router,webhooks_router,assistant_router,ai_router]:app.include_router(router)
