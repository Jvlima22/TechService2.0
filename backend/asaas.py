"""Cliente do Asaas por empresa.

Cada empresa recebe na própria conta Asaas: a chave vem de Configurações > Recebimentos (payment_settings),
nunca de uma chave global da plataforma. O ambiente (sandbox ou produção) é deduzido do prefixo da chave,
conforme a documentação do Asaas: chaves de sandbox começam com "$aact_hmlg_".
"""
import logging
import os
import re
from datetime import datetime, timedelta, timezone

import httpx

SANDBOX_URL = 'https://api-sandbox.asaas.com/v3'
PRODUCTION_URL = 'https://api.asaas.com/v3'
PAID_STATUSES = {'CONFIRMED', 'RECEIVED', 'RECEIVED_IN_CASH'}


class AsaasError(Exception):
    pass


def base_url(api_key):
    override = os.environ.get('ASAAS_API_URL', '').strip()
    if override:
        return override.rstrip('/')
    return SANDBOX_URL if api_key.startswith('$aact_hmlg_') else PRODUCTION_URL


def digits(value):
    return re.sub(r'\D', '', value or '')


class AsaasClient:
    def __init__(self, api_key):
        self.api_key = api_key
        self.url = base_url(api_key)

    async def _request(self, method, path, **kwargs):
        headers = {'access_token': self.api_key, 'Content-Type': 'application/json', 'User-Agent': 'TechService'}
        async with httpx.AsyncClient(timeout=20) as http:
            r = await http.request(method, f'{self.url}{path}', headers=headers, **kwargs)
        if r.status_code >= 400:
            # A resposta do Asaas não contém credenciais; registrar ajuda a diagnosticar cadastro incompleto.
            logging.warning('Asaas %s %s -> %s: %s', method, path, r.status_code, r.text[:500])
            raise AsaasError(f'Asaas respondeu HTTP {r.status_code}')
        return r.json()

    async def create_customer(self, name, email='', phone='', document=''):
        payload = {'name': name}
        if email:
            payload['email'] = email
        if len(digits(phone)) >= 10:
            payload['mobilePhone'] = digits(phone)[-11:]
        if len(digits(document)) in (11, 14):
            payload['cpfCnpj'] = digits(document)
        return await self._request('POST', '/customers', json=payload)

    async def create_payment(self, customer_id, value, order_id, description):
        due = (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat()
        return await self._request('POST', '/payments', json={
            'customer': customer_id,
            'billingType': 'UNDEFINED',  # o cliente escolhe Pix, boleto ou cartão na fatura do Asaas
            'value': value,
            'dueDate': due,
            'description': description[:500],
            'externalReference': external_reference(order_id),
        })

    async def get_payment(self, payment_id):
        return await self._request('GET', f'/payments/{payment_id}')


def external_reference(order_id):
    return f'TS_ORDER_{order_id}'


def order_id_from_reference(reference):
    reference = reference or ''
    return reference[len('TS_ORDER_'):] if reference.startswith('TS_ORDER_') else None


def company_client(company):
    """Cliente Asaas da empresa, ou None quando ela não configurou o Asaas como gateway."""
    settings = (company or {}).get('payment_settings') or {}
    key = (settings.get('gateway_api_key') or '').strip()
    if settings.get('gateway_provider') != 'asaas' or not key:
        return None
    return AsaasClient(key)
