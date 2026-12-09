"""Webhook de pagamentos do Asaas.

Nenhum dado do corpo do webhook é tratado como verdade. O corpo só indica qual cobrança olhar: o sistema consulta
essa cobrança na API do Asaas com a chave da própria empresa e usa apenas a resposta do Asaas. Assim, um POST forjado
não marca nenhuma OS como paga. Quando a empresa tiver um token de webhook configurado (payment_settings.asaas_webhook_token),
o cabeçalho "asaas-access-token" também precisa conferir.
"""
import logging
import secrets

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

import asaas
from core import Repo, audit, db, now, uid

router = APIRouter(prefix='/api/webhooks')
WORKER = {'id': 'asaas_system', 'name': 'Asaas', 'role': 'worker'}


@router.post('/asaas')
async def asaas_webhook(request: Request, tasks: BackgroundTasks):
    try:
        data = await request.json()
        event = data.get('event')
        payment = data.get('payment') or {}
    except Exception:
        raise HTTPException(400, 'Payload JSON inválido')

    if event not in ('PAYMENT_CONFIRMED', 'PAYMENT_RECEIVED'):
        return {'status': 'ignored'}
    order_id = asaas.order_id_from_reference(payment.get('externalReference'))
    payment_id = payment.get('id')
    if not order_id or not isinstance(payment_id, str) or not payment_id:
        return {'status': 'ignored', 'message': 'Referência externa não reconhecida'}

    order = await db.orders.find_one({'id': order_id}, {'_id': 0})
    if not order:
        return {'status': 'ignored', 'message': 'OS não encontrada'}
    repo = Repo({**WORKER, 'company_id': order['company_id']})
    company = await repo.one('companies')
    settings = company.get('payment_settings') or {}

    expected_token = settings.get('asaas_webhook_token')
    if expected_token and not secrets.compare_digest(request.headers.get('asaas-access-token', ''), expected_token):
        raise HTTPException(401, 'Token do webhook inválido')

    client = asaas.company_client(company)
    if not client:
        logging.warning('Webhook Asaas para empresa sem Asaas configurado: %s', company['id'])
        return {'status': 'ignored', 'message': 'Empresa sem Asaas configurado'}
    try:
        confirmed = await client.get_payment(payment_id)
    except Exception:
        # Falha temporária ao consultar o Asaas: devolve erro para o Asaas reenviar depois.
        logging.exception('Não foi possível confirmar a cobrança %s no Asaas', payment_id)
        raise HTTPException(503, 'Não foi possível confirmar o pagamento no Asaas')

    if confirmed.get('externalReference') != asaas.external_reference(order_id) or confirmed.get('status') not in asaas.PAID_STATUSES:
        logging.warning('Webhook Asaas não confirmado pela API: cobrança %s, status %s', payment_id, confirmed.get('status'))
        return {'status': 'ignored', 'message': 'Pagamento não confirmado pelo Asaas'}

    from orders import rounded, notify
    amount = rounded(confirmed.get('value') or 0)
    for _ in range(3):
        order = await repo.one('orders', {'id': order_id})
        if any(p.get('provider_id') == payment_id for p in order.get('payments', [])):
            return {'status': 'duplicate'}
        paid = rounded(min(order['total'], order.get('paid', 0) + amount))
        record = {'id': uid(), 'amount': amount, 'method': 'asaas', 'provider_id': payment_id, 'at': now(), 'actor': 'Asaas'}
        values = {'paid': paid, 'payments': order.get('payments', []) + [record], 'version': order['version'] + 1, 'updated_at': now()}
        if order['status'] == 'awaiting_payment':
            values['status'] = 'paid'
        result = await repo.update('orders', {'id': order_id, 'version': order['version']}, values)
        if result.modified_count:
            break
    else:
        raise HTTPException(409, 'OS em atualização; tente novamente')

    await repo.update('payments', {'$or': [{'provider_payment_id': payment_id}, {'checkout_id': payment_id}]}, {'status': 'PAID', 'updated_at': now()})
    await audit({**WORKER, 'company_id': order['company_id']}, 'payment_confirmed',
                f"Pagamento de R$ {amount:.2f} da OS #{order['number']} confirmado pelo Asaas", order_id,
                {'before': order.get('paid', 0), 'after': paid})
    await notify(repo, {**order, **values}, tasks)
    return {'status': 'success'}
