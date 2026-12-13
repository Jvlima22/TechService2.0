import asyncio
import hashlib
import secrets
import logging
import os
import uuid
import weakref
from datetime import datetime, timezone
from pathlib import Path
import jwt
from dotenv import load_dotenv
from fastapi import Depends, HTTPException
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from motor.motor_asyncio import AsyncIOMotorClient

load_dotenv(Path(__file__).parent / '.env')
MONGO_URL = os.environ['MONGO_URL']
DB_NAME = os.environ['DB_NAME']

# Um cliente do Mongo por event loop. O Motor prende o cliente ao loop em que
# ele é usado pela primeira vez, e o runtime da Vercel pode importar o app num
# loop e atender requisições em outro ("attached to a different loop"). Criar o
# cliente na hora do uso, dentro do loop atual, evita esse erro.
_clients = weakref.WeakKeyDictionary()

def mongo_client():
    loop = asyncio.get_running_loop()
    c = _clients.get(loop)
    if c is None:
        c = _clients[loop] = AsyncIOMotorClient(MONGO_URL, io_loop=loop)
    return c

def database():
    return mongo_client()[DB_NAME]

def close_clients():
    for c in list(_clients.values()): c.close()
    _clients.clear()

class _Database:
    """Mesmo uso de antes (db.users, db['files.files']), resolvido no loop atual."""
    def __getattr__(self, name): return getattr(database(), name)
    def __getitem__(self, name): return database()[name]

db = _Database()
JWT_SECRET = os.environ['JWT_SECRET']
bearer = HTTPBearer(auto_error=False)
def now(): return datetime.now(timezone.utc).isoformat()

# Links enviados por e-mail/WhatsApp (orçamento, nova senha) usam um código
# aleatório sem nenhum dado dentro. O banco guarda só o hash do código.
def new_link_token(): return secrets.token_urlsafe(32)
def token_hash(token): return hashlib.sha256(token.encode()).hexdigest()

# Campos da empresa que podem ir ao navegador. Nunca envie o documento inteiro:
# ele guarda tokens do gateway e OAuth (payment_settings) e caminhos internos.
PUBLIC_COMPANY_FIELDS = ('id','company_id','name','code','niche','custom_fields','demo','counter','logo_url','created_at','plan','plan_name','plan_status','users_limit','subscription_updated_at','ai_settings')
def public_company(company):
    from plans import limits  # limites do plano vigente, para a tela saber até onde vai
    plan = limits(company)
    return {**{k: company[k] for k in PUBLIC_COMPANY_FIELDS if k in company}, 'users_limit': plan['users_limit'], 'custom_fields_limit': plan['custom_fields_limit'], 'ai_actions_limit': plan['ai_actions_limit']}
def uid(): return str(uuid.uuid4())

def public_url(request=None):
    """Endereço público do app para links enviados ao cliente. APP_URL tem prioridade; depois FRONTEND_URL; por fim o próprio domínio da requisição."""
    base = os.environ.get('APP_URL') or os.environ.get('FRONTEND_URL') or (str(request.base_url) if request is not None else '')
    return base.strip().rstrip('/')

class Repo:
    """All tenant-owned data access must pass this company-scoped repository."""
    def __init__(self, principal): self.p = principal; self.company_id = principal['company_id']
    def scope(self, query=None): return {'$and': [{'company_id': self.company_id}, query or {}]}
    async def find(self, collection, query=None, limit=2000, sort='created_at'):
        return await db[collection].find(self.scope(query), {'_id': 0}).sort(sort, -1).to_list(limit)
    async def one(self, collection, query=None, required=True):
        doc = await db[collection].find_one(self.scope(query), {'_id': 0})
        if not doc and required: raise HTTPException(404, 'Registro não encontrado')
        return doc
    async def insert(self, collection, values):
        doc = {**values, 'company_id': self.company_id}
        doc.setdefault('id', uid()); doc.setdefault('created_at', now())
        await db[collection].insert_one(dict(doc))
        return doc
    async def update(self, collection, query, values):
        return await db[collection].update_one(self.scope(query), {'$set': values})
    async def push_field(self, field, limit):
        # A condição de tamanho fica na própria atualização para duas requisições simultâneas não passarem do limite.
        return await db.companies.update_one(self.scope({f'custom_fields.{limit - 1}': {'$exists': False}}), {'$push': {'custom_fields': field}})
    async def counter(self):
        doc = await db.companies.find_one_and_update(self.scope(), {'$inc': {'counter': 1}}, projection={'_id': 0}, return_document=True)
        return doc['counter']
    async def archive(self, collection, doc, actor_id):
        """Exclusão com cópia de segurança: o registro sai da coleção, mas fica em deleted_records."""
        await db.deleted_records.insert_one({'id': uid(), 'company_id': self.company_id, 'collection': collection, 'record': doc, 'deleted_at': now(), 'deleted_by': actor_id})
        return await db[collection].delete_one(self.scope({'id': doc['id']}))
    async def delete_many(self, collection, query):
        return await db[collection].delete_many(self.scope(query))

PERMISSIONS = {
    'admin': {'read', 'operate', 'finance', 'settings', 'users', 'audit', 'delete'},
    'technician': {'read', 'operate'},
    'customer': {'approve'},
    'worker': {'notify', 'expire'},
}
def authorize(p, action):
    if action not in PERMISSIONS.get(p.get('role'), set()):
        logging.warning('Permissão negada: papel=%r ação=%r', p.get('role'), action)
        raise HTTPException(403, 'Você não tem permissão para esta ação')

async def principal(auth: HTTPAuthorizationCredentials = Depends(bearer)):
    if not auth: raise HTTPException(401, 'Entre na sua conta')
    try:
        payload = jwt.decode(auth.credentials, JWT_SECRET, algorithms=['HS256'])
        if payload.get('scope') != 'session': raise ValueError()
    except Exception: raise HTTPException(401, 'Sessão inválida ou expirada')
    repo = Repo({'company_id': payload.get('company_id')})
    user = await repo.one('users', {'id': payload.get('sub'), 'active': True}, required=False)
    if not user: raise HTTPException(401, 'Sessão encerrada')
    return {'id': user['id'], 'name': user['name'], 'company_id': user['company_id'], 'role': user['role']}

def require(action):
    async def dep(p=Depends(principal)):
        authorize(p, action)
        return p
    return dep

async def audit(p, action, description, order_id=None, changes=None):
    await Repo(p).insert('audit', {'actor': p['name'], 'actor_id': p['id'], 'action': action, 'description': description, 'order_id': order_id, 'changes': changes or {}})

TECH_FIELDS = {'id','company_id','number','client_id','client_name','item','item_fields','custom_values','problem','diagnosis','quote','total','status','priority','technician_id','technician_name','due_date','created_at','updated_at','completed_at','version','approval_expires','approval_decision','cancel_reason'}
def order_view(order, p):
    if p['role'] == 'technician': return {k:v for k,v in order.items() if k in TECH_FIELDS}
    return {k:v for k,v in order.items() if k not in {'approval_hash','approval_jti'}}