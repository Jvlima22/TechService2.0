import os
import secrets
import logging
from fastapi import APIRouter, Request, HTTPException, Depends
from core import db, now, require, uid
from plans import PLAN_LIMITS, plan_id

router = APIRouter(prefix='/api/payment')

APPROVED_EVENTS = {'purchase_approved', 'subscription_renewed', 'subscription_active'}
CANCELED_EVENTS = {'subscription_canceled', 'refund', 'purchase_refunded', 'chargeback'}


def payload_secret(data):
    """A Cakto envia o segredo cadastrado no webhook dentro do corpo (campo "secret")."""
    nested = data.get('data') if isinstance(data.get('data'), dict) else {}
    return str(data.get('secret') or nested.get('secret') or '')


async def company_for(payload):
    custom_id = payload.get('custom_id') or (payload.get('metadata') or {}).get('company_id')
    company_code = (payload.get('metadata') or {}).get('company_code')
    if custom_id:
        return await db.companies.find_one({'id': custom_id})
    if company_code:
        return await db.companies.find_one({'code': company_code})
    # Os links de checkout são fixos e não levam a empresa; resta o e-mail do comprador.
    # Só vale para um administrador ativo e só quando aponta para uma única empresa.
    email = str((payload.get('customer') or {}).get('email') or payload.get('email') or '').strip().lower()
    if not email:
        return None
    admins = await db.users.find({'email': email, 'role': 'admin', 'active': True}, {'_id': 0, 'company_id': 1}).to_list(10)
    companies = {u['company_id'] for u in admins}
    if len(companies) != 1:
        if len(companies) > 1:
            logging.warning('Cakto: e-mail de comprador administra %s empresas; ativação ignorada', len(companies))
        return None
    return await db.companies.find_one({'id': companies.pop()})


@router.post('/webhooks/cakto')
async def cakto_webhook(request: Request):
    expected = os.environ.get('CAKTO_WEBHOOK_SECRET', '')
    if not expected:
        logging.error('CAKTO_WEBHOOK_SECRET não configurado: webhook da Cakto recusado')
        raise HTTPException(503, 'Webhook não configurado')
    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError()
    except Exception:
        raise HTTPException(400, 'Payload JSON inválido')
    if not secrets.compare_digest(payload_secret(data), expected):
        raise HTTPException(401, 'Segredo do webhook inválido')

    event = str(data.get('event') or data.get('type') or '').lower().replace('.', '_')
    payload = data.get('data') if isinstance(data.get('data'), dict) else data
    if event not in APPROVED_EVENTS | CANCELED_EVENTS:
        return {'status': 'received', 'event': event}

    company = await company_for(payload)
    if not company:
        logging.warning('Cakto: empresa não identificada para o evento %s', event)
        return {'status': 'ignored', 'message': 'Empresa não encontrada no sistema'}
    company_id = company['id']

    if event in APPROVED_EVENTS:
        product_name = str((payload.get('product') or {}).get('name') or payload.get('offer_name') or '').lower()
        new_plan = 'enterprise' if ('enterprise' in product_name or 'corporativo' in product_name) else 'starter' if 'starter' in product_name else 'pro'
        limits = PLAN_LIMITS[new_plan]
        await db.companies.update_one({'id': company_id}, {'$set': {
            'plan': new_plan, 'plan_name': limits['name'], 'plan_status': 'active',
            'users_limit': limits['users_limit'], 'demo': False, 'subscription_updated_at': now()}})
        await db.audit.insert_one({'company_id': company_id, 'id': uid(), 'actor': 'Cakto Gateway', 'actor_id': 'cakto_system',
                                   'action': 'plan_activated', 'description': f"Plano {limits['name']} ativado via Cakto", 'created_at': now()})
        return {'status': 'success', 'message': f'Plano {new_plan} ativado'}

    await db.companies.update_one({'id': company_id}, {'$set': {'plan_status': 'canceled', 'subscription_updated_at': now()}})
    await db.audit.insert_one({'company_id': company_id, 'id': uid(), 'actor': 'Cakto Gateway', 'actor_id': 'cakto_system',
                               'action': 'plan_canceled', 'description': 'Assinatura cancelada via Cakto', 'created_at': now()})
    return {'status': 'success', 'message': 'Assinatura cancelada'}


@router.get('/subscription')
async def get_subscription(p=Depends(require('settings'))):
    """
    Get current company subscription details and checkout URLs.
    """
    company = await db.companies.find_one({'id': p['company_id']}, {'_id': 0})
    if not company:
        raise HTTPException(404, 'Empresa não encontrada')

    current_plan = plan_id(company)
    plan_info = PLAN_LIMITS[current_plan]

    checkout_urls = {
        'starter': {
            'monthly': os.environ.get('CAKTO_CHECKOUT_STARTER_MONTHLY', 'https://pay.cakto.com.br/byvqwzf_1104578'),
            'annual': os.environ.get('CAKTO_CHECKOUT_STARTER_ANNUAL', 'https://pay.cakto.com.br/bed9jz4')
        },
        'pro': {
            'monthly': os.environ.get('CAKTO_CHECKOUT_PRO_MONTHLY', 'https://pay.cakto.com.br/d97ai8v_1104582'),
            'annual': os.environ.get('CAKTO_CHECKOUT_PRO_ANNUAL', 'https://pay.cakto.com.br/poqag6s')
        },
        'enterprise': {
            'monthly': os.environ.get('CAKTO_CHECKOUT_ENTERPRISE_MONTHLY', 'https://pay.cakto.com.br/34mt2ad_1104585'),
            'annual': os.environ.get('CAKTO_CHECKOUT_ENTERPRISE_ANNUAL', 'https://pay.cakto.com.br/bf7oo52')
        }
    }

    return {
        'company_id': company['id'],
        'company_name': company['name'],
        'plan_id': current_plan,
        'plan_name': plan_info['name'],
        'plan_status': company.get('plan_status', 'active'),
        'users_limit': company.get('users_limit', plan_info['users_limit']),
        'demo': company.get('demo', False),
        'checkout_urls': checkout_urls
    }
