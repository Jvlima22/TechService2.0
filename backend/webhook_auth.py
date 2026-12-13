"""Autenticação dos webhooks de pagamento (Cakto e Asaas).

Sem o segredo configurado, ou com segredo errado, o webhook é recusado com
401 (falha fechada). Os segredos nunca vão para os logs.
"""
import hashlib
import hmac
import logging
import os
import secrets
import time

from fastapi import HTTPException

# A Cakto recomenda recusar assinaturas com mais de 5 minutos (evita reenvio
# de uma requisição capturada).
MAX_SIGNATURE_AGE = 300


def _unauthorized(reason):
    logging.warning('Webhook recusado: %s', reason)
    return HTTPException(401, 'Webhook não autorizado')


def _secret(name):
    value = os.environ.get(name, '').strip()
    if not value:
        raise _unauthorized(f'{name} não configurado')
    return value


def verify_cakto(raw_body: bytes, headers, body) -> None:
    """Cakto: assinatura HMAC-SHA256 de "{timestamp}.{corpo}" no cabeçalho
    X-Cakto-Signature (v1=...). Sem assinatura, aceita o campo "secret" do corpo,
    que a Cakto também envia."""
    secret = _secret('CAKTO_WEBHOOK_SECRET')
    signature = (headers.get('x-cakto-signature') or '').strip()
    if signature:
        timestamp = (headers.get('x-cakto-timestamp') or '').strip()
        if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > MAX_SIGNATURE_AGE:
            raise _unauthorized('Cakto: timestamp ausente ou fora do prazo')
        digest = hmac.new(secret.encode(), timestamp.encode() + b'.' + raw_body, hashlib.sha256).hexdigest()
        if not secrets.compare_digest(signature, f'v1={digest}'):
            raise _unauthorized('Cakto: assinatura inválida')
        return
    body_secret = body.get('secret') if isinstance(body, dict) else None
    if not isinstance(body_secret, str) or not secrets.compare_digest(body_secret, secret):
        raise _unauthorized('Cakto: sem assinatura e com secret inválido')


def verify_asaas(headers) -> None:
    """Asaas: token escolhido no painel, enviado no cabeçalho asaas-access-token."""
    token = _secret('ASAAS_WEBHOOK_TOKEN')
    received = headers.get('asaas-access-token') or ''
    if not received or not secrets.compare_digest(received, token):
        raise _unauthorized('Asaas: token inválido')
