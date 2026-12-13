"""Recursos de IA (Claude, da Anthropic).

Três recursos, todos revisados por uma pessoa antes de valerem:
1. Sugestão de diagnóstico e orçamento: lê o item, o defeito, as fotos da OS e o histórico de preços da própria empresa.
   Devolve uma sugestão; nada é gravado na OS até o técnico salvar o orçamento.
2. Preencher a OS por foto ou texto: lê a etiqueta, a placa ou um relato livre e devolve os campos do formulário.
3. Explicação para leigo na página de aprovação, em teste A/B: metade das OS mostra a explicação, a outra metade não,
   para medir se a taxa de aprovação muda (veja /api/ai/explanation-report).

Cada chamada consome uma "ação" da cota mensal do plano (plans.PLAN_LIMITS). O consumo e os tokens ficam em ai_usage.
Para proteger dados pessoais, nome, telefone, e-mail e documento do cliente nunca vão para a IA.
"""
import base64
import hashlib
import io
import json
import logging
import os
import re
import unicodedata
from datetime import datetime, timezone
from statistics import median

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

import storage
from core import Repo, audit, db, now, require
from models import AISettingsInput
from plans import limits
from templates import template, validate_fields

router = APIRouter(prefix='/api')
DEFAULT_MODEL = 'claude-haiku-5-5'
MAX_IMAGE_SIDE = 1568  # acima disso a API reduz a imagem de qualquer forma; reduzir antes economiza tokens e banda
MAX_ORDER_IMAGES = 3
APPROVED_STATUSES = ['approved', 'awaiting_payment', 'paid', 'in_progress', 'completed', 'delivered']

_client = None


def model():
    return os.environ.get('AI_MODEL', '').strip() or DEFAULT_MODEL


def configured():
    return bool(os.environ.get('ANTHROPIC_API_KEY'))


def client():
    global _client
    if _client is None:
        import anthropic
        # A função da Vercel tem até 60 s (vercel.json); o tempo limite e a nova tentativa cabem nesse prazo.
        _client = anthropic.AsyncAnthropic(timeout=40.0, max_retries=1)
    return _client


def current_month():
    return datetime.now(timezone.utc).strftime('%Y-%m')


def company_settings(company):
    return {'customer_explanation': True, **(company.get('ai_settings') or {})}


# --- Cota mensal -----------------------------------------------------------------------------------------------

async def reserve(company, feature):
    """Reserva uma ação da cota do mês antes da chamada. A condição fica na própria atualização para duas
    requisições simultâneas não passarem do limite."""
    if not configured():
        raise HTTPException(503, 'A IA ainda não foi ativada neste sistema.')
    limit = limits(company)['ai_actions_limit']
    key = current_month()
    scope = {'company_id': company['id'], 'id': key}
    await db.ai_usage.update_one(scope, {'$setOnInsert': {**scope, 'month': key, 'actions': 0, 'input_tokens': 0, 'output_tokens': 0, 'features': {}, 'created_at': now()}}, upsert=True)
    result = await db.ai_usage.update_one({**scope, 'actions': {'$lt': limit}}, {'$inc': {'actions': 1, f'features.{feature}': 1}})
    if not result.modified_count:
        raise HTTPException(402, f'As {limit} ações de IA do seu plano neste mês acabaram. Faça upgrade em Planos ou aguarde o próximo mês.')
    return key


async def refund(company, key, feature):
    await db.ai_usage.update_one({'company_id': company['id'], 'id': key}, {'$inc': {'actions': -1, f'features.{feature}': -1}})


async def record_tokens(company, key, usage):
    if usage is None:
        return
    await db.ai_usage.update_one({'company_id': company['id'], 'id': key}, {'$inc': {
        'input_tokens': getattr(usage, 'input_tokens', 0) or 0,
        'output_tokens': getattr(usage, 'output_tokens', 0) or 0,
    }})


# --- Chamada ao modelo --------------------------------------------------------------------------------------------

async def ask(company, feature, system, content, schema, effort='low', max_tokens=2000):
    """Uma chamada com saída em JSON garantida pelo esquema. Ações que falham não contam na cota."""
    import anthropic
    key = await reserve(company, feature)
    try:
        response = await client().messages.create(
            model=model(),
            max_tokens=max_tokens,  # inclui o raciocínio interno do modelo, por isso folgado
            system=system,
            messages=[{'role': 'user', 'content': content}],
            output_config={'effort': effort, 'format': {'type': 'json_schema', 'schema': schema}},
        )
    except anthropic.APIError:
        await refund(company, key, feature)
        logging.exception('Falha na chamada de IA (%s)', feature)
        raise HTTPException(502, 'A IA não respondeu agora. Tente novamente em instantes.')
    await record_tokens(company, key, getattr(response, 'usage', None))
    if response.stop_reason == 'refusal':
        await refund(company, key, feature)
        raise HTTPException(422, 'A IA não pôde responder a este pedido. Preencha manualmente.')
    text = next((b.text for b in response.content if getattr(b, 'type', '') == 'text'), None)
    if response.stop_reason == 'max_tokens' or not text:
        await refund(company, key, feature)
        raise HTTPException(502, 'A resposta da IA veio incompleta. Tente novamente.')
    try:
        return json.loads(text)
    except ValueError:
        await refund(company, key, feature)
        logging.error('Resposta de IA fora do formato (%s): %s', feature, text[:500])
        raise HTTPException(502, 'A resposta da IA veio em formato inesperado. Tente novamente.')


def image_block(data):
    """Reduz a foto e converte para JPEG antes de enviar. Devolve None se a imagem não puder ser lida."""
    from PIL import Image, ImageOps
    Image.MAX_IMAGE_PIXELS = 50_000_000
    try:
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
        img.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE))
        if img.mode != 'RGB':
            img = img.convert('RGB')
        out = io.BytesIO()
        img.save(out, 'JPEG', quality=85)
    except Exception:
        logging.warning('Imagem ignorada pela IA: não foi possível ler o arquivo')
        return None
    return {'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/jpeg', 'data': base64.standard_b64encode(out.getvalue()).decode()}}


def money(value):
    return f"R$ {value:,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


def words(text):
    text = unicodedata.normalize('NFKD', (text or '').lower()).encode('ascii', 'ignore').decode()
    return {w for w in re.findall(r'[a-z0-9]+', text) if len(w) > 2}


def item_description(order, company):
    fields = template(company['niche'])['fields']
    values = order.get('item_fields') or {}
    lines = [f"- {f['name']}: {values[f['id']]}" for f in fields if values.get(f['id']) not in (None, '')]
    return '\n'.join(lines) or '- (sem dados adicionais)'


async def price_history(repo, order, limit=40):
    """Preços que a empresa já cobrou em orçamentos aprovados pelo cliente, agrupados por descrição e ordenados
    pela semelhança com a OS atual."""
    past = await repo.find('orders', {'status': {'$in': APPROVED_STATUSES}, 'id': {'$ne': order['id']}}, limit=400)
    groups = {}
    for o in past:
        for line in o.get('quote') or []:
            name = ' '.join(str(line.get('description', '')).split())
            if len(name) < 2:
                continue
            g = groups.setdefault(name.lower(), {'description': name, 'prices': [], 'items': []})
            g['prices'].append(float(line.get('unit_price') or 0))
            if len(g['items']) < 2 and o.get('item') not in g['items']:
                g['items'].append(o.get('item'))
    target = words(f"{order.get('item')} {order.get('problem')} {order.get('diagnosis')} {' '.join(map(str, (order.get('item_fields') or {}).values()))}")
    def score(g):
        return (len(target & words(f"{g['description']} {' '.join(map(str, g['items']))}")), len(g['prices']))
    ranked = sorted(groups.values(), key=score, reverse=True)[:limit]
    return [{'description': g['description'], 'median_price': round(median(g['prices']), 2), 'times': len(g['prices']), 'examples': g['items']} for g in ranked]


async def order_images(repo, order_id):
    files = await repo.find('attachments', {'order_id': order_id, 'is_deleted': False}, limit=MAX_ORDER_IMAGES)
    blocks = []
    for f in files:
        try:
            data = await storage.get_object(f['storage_path'])
        except Exception:
            logging.warning('Foto %s indisponível para a IA', f.get('id'))
            continue
        block = image_block(data)
        if block:
            blocks.append(block)
    return blocks


# --- 1. Sugestão de diagnóstico e orçamento -----------------------------------------------------------------------

QUOTE_SYSTEM = """Você ajuda técnicos de uma assistência a montar o diagnóstico e o orçamento de uma ordem de serviço (OS).
O técnico revisa tudo antes de enviar ao cliente; sua resposta é um rascunho.

Regras:
- Escreva em português do Brasil, em tom profissional e direto.
- O diagnóstico descreve a causa provável do defeito relatado e o serviço proposto. Se o defeito não puder ser
  confirmado só pelo relato e pelas fotos, diga o que precisa ser testado em vez de afirmar a causa.
- Cada item do orçamento é uma peça ou um serviço. Não invente itens que o defeito não justifica.
- Preços: use somente o histórico de preços da empresa. Quando um item corresponder a uma linha do histórico, use o
  preço mediano dela e marque price_source como "historico". Quando não houver referência no histórico, use
  unit_price 0 e price_source "sem_referencia"; o técnico define o preço. Nunca estime preço de mercado.
- checks: testes que o técnico deve fazer para confirmar o diagnóstico (no máximo 5).
- missing_info: informações que faltam na OS e mudariam o orçamento (no máximo 3).
- confidence: "baixa" quando o relato é vago ou as fotos não mostram o defeito; "alta" só quando o defeito é evidente."""

QUOTE_SCHEMA = {
    'type': 'object',
    'properties': {
        'diagnosis': {'type': 'string'},
        'lines': {'type': 'array', 'items': {
            'type': 'object',
            'properties': {
                'description': {'type': 'string'},
                'quantity': {'type': 'number'},
                'unit_price': {'type': 'number'},
                'price_source': {'type': 'string', 'enum': ['historico', 'sem_referencia']},
            },
            'required': ['description', 'quantity', 'unit_price', 'price_source'],
            'additionalProperties': False,
        }},
        'checks': {'type': 'array', 'items': {'type': 'string'}},
        'missing_info': {'type': 'array', 'items': {'type': 'string'}},
        'confidence': {'type': 'string', 'enum': ['baixa', 'media', 'alta']},
    },
    'required': ['diagnosis', 'lines', 'checks', 'missing_info', 'confidence'],
    'additionalProperties': False,
}


def clean_quote(raw, known_prices):
    lines = []
    for line in (raw.get('lines') or [])[:20]:
        description = ' '.join(str(line.get('description', '')).split())[:200]
        if len(description) < 2:
            continue
        try:
            quantity = float(line.get('quantity') or 1)
            price = float(line.get('unit_price') or 0)
        except (TypeError, ValueError):
            quantity, price = 1.0, 0.0
        quantity = min(max(quantity, 0.01), 10000)
        source = line.get('price_source')
        # Preço que não veio do histórico não é aceito, mesmo que o modelo tenha preenchido.
        if source != 'historico' or round(price, 2) not in known_prices:
            price, source = 0.0, 'sem_referencia'
        lines.append({'description': description, 'quantity': round(quantity, 2), 'unit_price': round(price, 2), 'price_source': source})
    return {
        'diagnosis': str(raw.get('diagnosis', '')).strip()[:5000],
        'lines': lines,
        'checks': [str(c).strip()[:300] for c in (raw.get('checks') or [])[:5] if str(c).strip()],
        'missing_info': [str(c).strip()[:300] for c in (raw.get('missing_info') or [])[:3] if str(c).strip()],
        'confidence': raw.get('confidence') if raw.get('confidence') in ('baixa', 'media', 'alta') else 'baixa',
    }


async def quote_request(repo, company, order):
    """Monta o pedido de sugestão (fotos + texto) e devolve também o histórico usado. Reaproveitado por scripts/avaliar_ia.py."""
    history = await price_history(repo, order)
    images = await order_images(repo, order['id'])
    history_text = '\n'.join(f"- {h['description']} | preço mediano {money(h['median_price'])} | cobrado {h['times']}x | ex.: {', '.join(map(str, h['examples']))}" for h in history) or '(a empresa ainda não tem orçamentos aprovados)'
    current = ''
    if order.get('diagnosis') or order.get('quote'):
        current = f"\n\nRascunho atual do técnico (melhore, não descarte sem motivo):\nDiagnóstico: {order.get('diagnosis') or '(vazio)'}\nItens: " + '; '.join(f"{l['description']} ({l['quantity']} x {money(l['unit_price'])})" for l in order.get('quote') or [])
    prompt = f"""Segmento da empresa: {template(company['niche'])['name']}
Item: {order['item']}
{item_description(order, company)}

Defeito relatado pelo cliente:
{order['problem']}{current}

Histórico de preços da empresa (orçamentos aprovados):
{history_text}

Fotos anexadas à OS: {len(images)}."""
    return [*images, {'type': 'text', 'text': prompt}], history


@router.post('/orders/{order_id}/ai/quote')
async def suggest_quote(order_id: str, p=Depends(require('operate'))):
    repo = Repo(p)
    company = await repo.one('companies')
    order = await repo.one('orders', {'id': order_id})
    if order['status'] not in ['diagnosis', 'rejected']:
        raise HTTPException(409, 'A sugestão só pode ser usada durante o diagnóstico ou a revisão do orçamento')
    content, history = await quote_request(repo, company, order)
    raw = await ask(company, 'quote', QUOTE_SYSTEM, content, QUOTE_SCHEMA, effort='medium', max_tokens=8000)
    suggestion = clean_quote(raw, {h['median_price'] for h in history})
    await repo.insert('ai_suggestions', {'order_id': order_id, 'feature': 'quote', 'model': model(), 'output': suggestion, 'actor_id': p['id']})
    await audit(p, 'ai_quote_suggested', 'Sugestão de diagnóstico e orçamento gerada pela IA', order_id)
    return suggestion


# --- 2. Preencher a OS por foto ou texto livre ----------------------------------------------------------------------

EXTRACT_SYSTEM = """Você preenche o formulário de abertura de uma ordem de serviço a partir de uma foto (etiqueta, placa,
nota fiscal, tela do aparelho) e/ou de um texto livre do atendente.
- Copie os valores exatamente como aparecem; não adivinhe. Campo que não aparece fica com string vazia.
- item: nome curto do equipamento, veículo ou serviço (ex.: "iPhone 13 Pro 128 GB", "Gol 1.0 2015").
- problem: o defeito relatado, reescrito de forma clara, somente se estiver no texto. Não invente defeito a partir da foto.
- Em campos de opção, use exatamente uma das opções listadas ou string vazia."""


def extract_schema(fields):
    props = {}
    for f in fields:
        props[f['id']] = {'type': 'string', 'enum': [*f['options'], '']} if f['type'] == 'select' and f.get('options') else {'type': 'string'}
    return {
        'type': 'object',
        'properties': {
            'item': {'type': 'string'},
            'fields': {'type': 'object', 'properties': props, 'required': list(props), 'additionalProperties': False},
            'problem': {'type': 'string'},
        },
        'required': ['item', 'fields', 'problem'],
        'additionalProperties': False,
    }


def clean_fields(values, fields):
    clean = {}
    for f in fields:
        value = str(values.get(f['id'], '')).strip()
        if not value:
            continue
        if f['type'] == 'number':
            value = value.replace('.', '').replace(',', '.') if re.fullmatch(r'[\d.]+(,\d+)?', value) else value
        try:
            validate_fields({f['id']: value}, [f])
        except HTTPException:
            continue
        clean[f['id']] = value[:2000]
    return clean


@router.post('/ai/extract-item')
async def extract_item(text: str = Form(''), file: UploadFile | None = File(None), p=Depends(require('operate'))):
    repo = Repo(p)
    company = await repo.one('companies')
    text = text.strip()[:5000]
    content = []
    if file is not None:
        # Mesmo limite e checagem de formato dos anexos (a Vercel recusa corpos acima de 4,5 MB).
        data = await file.read(storage.MAX_BYTES + 1)
        storage.check_image(file.content_type, data, 'fotos')
        block = image_block(data)
        if not block:
            raise HTTPException(422, 'Não foi possível ler esta imagem')
        content.append(block)
    if not content and len(text) < 3:
        raise HTTPException(422, 'Envie uma foto ou descreva o atendimento')
    tpl = template(company['niche'])
    field_list = '\n'.join(f"- {f['id']}: {f['name']}" + (f" (opções: {', '.join(f['options'])})" if f.get('options') else '') for f in tpl['fields'])
    content.append({'type': 'text', 'text': f"Segmento: {tpl['name']}\nCampos do formulário:\n{field_list}\n\nTexto do atendente:\n{text or '(nenhum)'}"})
    raw = await ask(company, 'extract', EXTRACT_SYSTEM, content, extract_schema(tpl['fields']), effort='low', max_tokens=3000)
    return {
        'item': str(raw.get('item', '')).strip()[:150],
        'item_fields': clean_fields(raw.get('fields') or {}, tpl['fields']),
        'problem': str(raw.get('problem', '')).strip()[:5000],
    }


# --- 3. Explicação para leigo na página de aprovação (teste A/B) ---------------------------------------------------

EXPLAIN_SYSTEM = """Você explica a um cliente leigo, em português do Brasil, o orçamento que uma assistência técnica enviou.
- Use somente o que está no diagnóstico e nos itens do orçamento. Não acrescente defeitos, riscos, prazos, garantias
  nem valores que não estejam lá.
- Explique o que está errado, o que será feito e por que cada item é necessário, sem jargão técnico.
- No máximo 120 palavras, em 1 a 3 parágrafos curtos. Sem saudação e sem pedir que o cliente aprove."""

EXPLAIN_SCHEMA = {'type': 'object', 'properties': {'explanation': {'type': 'string'}}, 'required': ['explanation'], 'additionalProperties': False}


def quote_hash(order):
    return hashlib.sha256(json.dumps([order.get('diagnosis'), order.get('quote')], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def variant_for(order_id):
    return 'ia' if int(hashlib.sha256(order_id.encode()).hexdigest()[:8], 16) % 2 == 0 else 'controle'


async def customer_explanation(repo, company, order):
    """Texto para a página pública, ou None. Nunca falha: sem IA, a página funciona como antes."""
    stored = order.get('ai_explanation') or {}
    current_hash = quote_hash(order)
    if stored.get('text') and stored.get('quote_hash') == current_hash:
        return stored['text']
    if order['status'] != 'awaiting' or order.get('approval_decision'):
        return None
    if not configured() or not company_settings(company)['customer_explanation']:
        return None
    variant = stored.get('variant') or variant_for(order['id'])
    if variant == 'controle':
        if not stored.get('variant'):
            await repo.update('orders', {'id': order['id']}, {'ai_explanation': {'variant': variant, 'at': now()}})
        return None
    lines = '\n'.join(f"- {l['description']}: {l['quantity']} x {money(l['unit_price'])}" for l in order.get('quote') or [])
    prompt = f"Item: {order['item']}\nDefeito relatado: {order['problem']}\n\nDiagnóstico do técnico:\n{order['diagnosis']}\n\nItens do orçamento:\n{lines}\nTotal: {money(order['total'])}"
    try:
        raw = await ask(company, 'explanation', EXPLAIN_SYSTEM, [{'type': 'text', 'text': prompt}], EXPLAIN_SCHEMA, effort='low', max_tokens=2000)
    except HTTPException:
        await repo.update('orders', {'id': order['id']}, {'ai_explanation': {'variant': variant, 'at': now(), 'failed': True}})
        return None
    text = str(raw.get('explanation', '')).strip()[:1500]
    if not text:
        return None
    await repo.update('orders', {'id': order['id']}, {'ai_explanation': {'variant': variant, 'text': text, 'quote_hash': current_hash, 'model': model(), 'at': now()}})
    return text


@router.get('/ai/explanation-report')
async def explanation_report(p=Depends(require('audit'))):
    """Taxa de aprovação com e sem a explicação. Só entram OS em que o cliente já respondeu."""
    orders = await Repo(p).find('orders', {'ai_explanation.variant': {'$in': ['ia', 'controle']}}, limit=5000)
    groups = {'ia': {'approved': 0, 'rejected': 0}, 'controle': {'approved': 0, 'rejected': 0}}
    for o in orders:
        decision = (o.get('approval_decision') or {}).get('decision')
        exp = o['ai_explanation']
        if decision not in ('approved', 'rejected') or (exp['variant'] == 'ia' and not exp.get('text')):
            continue
        groups[exp['variant']][decision] += 1
    for g in groups.values():
        answered = g['approved'] + g['rejected']
        g['answered'] = answered
        g['approval_rate'] = round(g['approved'] / answered, 3) if answered else None
    return {**groups, 'enough_data': min(groups['ia']['answered'], groups['controle']['answered']) >= 30}


# --- Consumo e configurações ---------------------------------------------------------------------------------------

@router.get('/ai/usage')
async def usage(p=Depends(require('read'))):
    repo = Repo(p)
    company = await repo.one('companies')
    key = current_month()
    doc = await db.ai_usage.find_one({'company_id': company['id'], 'id': key}, {'_id': 0}) or {}
    limit = limits(company)['ai_actions_limit']
    used = doc.get('actions', 0)
    return {'configured': configured(), 'month': key, 'limit': limit, 'used': used, 'remaining': max(limit - used, 0), 'features': doc.get('features', {}), **company_settings(company)}


@router.put('/ai/settings')
async def update_settings(data: AISettingsInput, p=Depends(require('settings'))):
    repo = Repo(p)
    await repo.update('companies', {}, {'ai_settings': data.model_dump()})
    await audit(p, 'ai_settings_updated', 'Explicação para o cliente ' + ('ativada' if data.customer_explanation else 'desativada'))
    return data.model_dump()
