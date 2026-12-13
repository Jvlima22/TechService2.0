import os
from datetime import datetime, timezone, timedelta
from decimal import Decimal, ROUND_HALF_UP
from fastapi import APIRouter, Depends, HTTPException, BackgroundTasks
from core import Repo, db, require, now, uid, audit, order_view, authorize, new_link_token, token_hash
from models import OrderInput, OrderUpdate, QuoteInput, Transition, Decision, Payment
from templates import template, validate_fields, status_label, STATUSES, TRANSITIONS
import asaas

from email_templates import money
router = APIRouter(prefix='/api')
def rounded(value): return float(Decimal(str(value)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP))
def total_quote(lines): return rounded(sum(Decimal(str(l['quantity'])) * Decimal(str(l['unit_price'])) for l in lines))

def pix_tlv(tag, value):
    value=str(value); return f'{tag}{len(value):02d}{value}'

def pix_payload(key, amount, merchant='TECH SERVICE', city='SAO PAULO'):
    merchant_info=pix_tlv('00','BR.GOV.BCB.PIX')+pix_tlv('01',key)
    payload='000201'+pix_tlv('26',merchant_info)+'520400005303986'+pix_tlv('54',f'{amount:.2f}')+'5802BR'+pix_tlv('59',merchant[:25].upper())+pix_tlv('60',city[:15].upper())+pix_tlv('62',pix_tlv('05','***'))+'6304'
    crc=0xFFFF
    for byte in (payload+'0000').encode('ascii'):
        crc ^= byte << 8
        for _ in range(8): crc=((crc<<1)^0x1021)&0xFFFF if crc&0x8000 else (crc<<1)&0xFFFF
    return payload[:-4]+f'{crc:04X}'

async def commit(repo, order, values):
    values.update({'version':order['version']+1,'updated_at':now()})
    result = await repo.update('orders', {'id':order['id'],'version':order['version']}, values)
    if not result.modified_count: raise HTTPException(409, 'A ordem foi atualizada. Recarregue e tente novamente.')
    return {**order, **values}

async def notify(repo, order, tasks, link='', custom_text=None, kind=None):
    from notifications import enqueue, process_company
    await enqueue(repo, order, link, custom_text, kind)
    tasks.add_task(process_company, repo.company_id)

async def expire(repo, order):
    if order['status']=='awaiting' and order.get('approval_expires','z') < now():
        order = await commit(repo, order, {'status':'diagnosis','approval_hash':'','approval_expired':True})
        p={'id':'system','name':'Sistema','role':'worker','company_id':repo.company_id}
        authorize(p, 'expire')
        await audit(p,'approval_expired','Orçamento expirou e voltou para diagnóstico',order['id'])
    return order

@router.get('/orders')
async def orders(status: str='', search: str='', technician_id: str='', p=Depends(require('read'))):
    repo=Repo(p); query={}
    if status: query['status']=status
    if technician_id: query['technician_id']=technician_id
    result = await repo.find('orders', query)
    result = [await expire(repo,o) for o in result]
    if status: result=[o for o in result if o['status']==status]
    if search:
        search=search.lower()
        result=[o for o in result if search in f"{o['number']} {o['client_name']} {o['item']}".lower()]
    return [order_view(o,p) for o in result]

@router.post('/orders')
async def create_order(data:OrderInput, tasks:BackgroundTasks, p=Depends(require('operate'))):
    repo=Repo(p); company=await repo.one('companies'); client=await repo.one('clients',{'id':data.client_id})
    tech=await repo.one('users',{'id':data.technician_id,'active':True}) if data.technician_id else None
    validate_fields(data.item_fields,template(company['niche'])['fields']); validate_fields(data.custom_values,company['custom_fields'])
    item=await repo.insert('items',{'client_id':client['id'],'name':data.item,'fields':data.item_fields})
    order=await repo.insert('orders',{**data.model_dump(),'item_id':item['id'],'client_name':client['name'],'number':await repo.counter(),'technician_name':tech['name'] if tech else 'Não atribuído','status':'open','diagnosis':'','quote':[],'total':0,'paid':0,'payments':[],'version':1,'updated_at':now()})
    await audit(p,'order_created',f"OS #{order['number']} aberta",order['id'])
    await notify(repo,order,tasks)
    return order_view(order,p)

@router.get('/orders/{order_id}')
async def order_detail(order_id:str,p=Depends(require('read'))):
    repo=Repo(p); order=await expire(repo,await repo.one('orders',{'id':order_id}))
    history=await repo.find('audit',{'order_id':order_id})
    if p['role']!='admin': history=[h for h in history if h['action']!='payment_recorded']
    return {'order':order_view(order,p),'client':await repo.one('clients',{'id':order['client_id']}),'history':history,'notifications':await repo.find('notifications',{'order_id':order_id}),'attachments':await repo.find('attachments',{'order_id':order_id,'is_deleted':False})}

@router.put('/orders/{order_id}')
async def update_order(order_id:str,data:OrderUpdate,p=Depends(require('operate'))):
    repo=Repo(p); order=await expire(repo,await repo.one('orders',{'id':order_id}))
    if order['status'] in ['delivered','cancelled']: raise HTTPException(409,'Ordem entregue ou cancelada não pode ser editada')
    values={k:v for k,v in data.model_dump(exclude_unset=True).items() if v is not None}
    if not values: raise HTTPException(422,'Informe pelo menos um campo para alterar')
    company=await repo.one('companies')
    if 'item_fields' in values: validate_fields(values['item_fields'],template(company['niche'])['fields'])
    if 'custom_values' in values: validate_fields(values['custom_values'],company['custom_fields'])
    if 'technician_id' in values:
        tech=await repo.one('users',{'id':values['technician_id'],'active':True}) if values['technician_id'] else None
        values['technician_name']=tech['name'] if tech else 'Não atribuído'
    new=await commit(repo,order,values)
    if order.get('item_id') and ('item' in values or 'item_fields' in values):
        await repo.update('items',{'id':order['item_id']},{'name':new['item'],'fields':new.get('item_fields',{})})
    changes={k:{'before':order.get(k),'after':v} for k,v in values.items() if k!='technician_name'}
    await audit(p,'order_updated',f"OS #{order['number']} editada",order_id,changes)
    return order_view(new,p)

# Excluir é só do admin. OS com pagamento registrado não pode sumir do financeiro: nesse caso, cancele.
@router.delete('/orders/{order_id}')
async def delete_order(order_id:str,p=Depends(require('delete'))):
    repo=Repo(p); order=await repo.one('orders',{'id':order_id})
    if order.get('paid',0)>0: raise HTTPException(409,'Esta ordem tem pagamentos registrados. Cancele a ordem em vez de excluir')
    await repo.archive('orders',order,p['id'])
    await repo.delete_many('notifications',{'order_id':order_id,'state':{'$in':['pending','retry']}})
    await audit(p,'order_deleted',f"OS #{order['number']} excluída",order_id)
    return {'ok':True}

@router.put('/orders/{order_id}/quote')
async def quote(order_id:str,data:QuoteInput,p=Depends(require('operate'))):
    repo=Repo(p); order=await expire(repo,await repo.one('orders',{'id':order_id}))
    if order['status'] not in ['diagnosis','rejected']: raise HTTPException(409,'Orçamento só pode ser editado durante diagnóstico ou revisão')
    lines=[l.model_dump() for l in data.quote]; total=total_quote(lines)
    new=await commit(repo,order,{'diagnosis':data.diagnosis,'quote':lines,'total':total,'approval_hash':''})
    await audit(p,'quote_updated','Diagnóstico e orçamento atualizados',order_id,{'before':order['total'],'after':total})
    return order_view(new,p)

async def request_approval(repo,order,p,tasks):
    if not order.get('quote') or not order.get('diagnosis'): raise HTTPException(422,'Registre o diagnóstico e pelo menos um item de orçamento')
    expires=datetime.now(timezone.utc)+timedelta(days=3)
    # Código aleatório no link: não carrega ID de empresa, de OS nem assinatura.
    token=new_link_token();hashed=token_hash(token)
    new=await commit(repo,order,{'status':'awaiting','approval_hash':hashed,'approval_expires':expires.isoformat(),'approval_decision':None})
    await db.approval_links.delete_many({'company_id':repo.company_id,'order_id':order['id']})
    await db.approval_links.insert_one({'_id':hashed,'company_id':repo.company_id,'order_id':order['id'],'expires_at':expires,'purge_at':expires+timedelta(days=30)})
    await audit(p,'status_changed','Orçamento enviado para aprovação',order['id'],{'from':order['status'],'to':'awaiting'})
    link=f"{os.environ['APP_URL'].rstrip('/')}/p/{token}"
    await notify(repo,new,tasks,link)
    return {'order':order_view(new,p),'approval_url':link}

@router.post('/orders/{order_id}/status')
async def transition(order_id:str,data:Transition,tasks:BackgroundTasks,p=Depends(require('operate'))):
    repo=Repo(p); order=await expire(repo,await repo.one('orders',{'id':order_id}))
    if data.status not in TRANSITIONS.get(order['status'],[]): raise HTTPException(409,'Transição de status não permitida')
    if data.status=='delivered': authorize(p,'finance')
    if data.status=='cancelled' and len(data.reason.strip())<3: raise HTTPException(422,'Informe o motivo do cancelamento')
    if data.status=='awaiting': return await request_approval(repo,order,p,tasks)
    values={'status':data.status}
    if data.status=='diagnosis': values['approval_hash']=''
    if data.status=='cancelled': values['cancel_reason']=data.reason
    if data.status=='completed': values['completed_at']=now()
    new=await commit(repo,order,values)
    company=await repo.one('companies')
    await audit(p,'status_changed',f"Status alterado para {status_label(company.get('niche'),data.status)}"+(f': {data.reason}' if data.reason else ''),order_id,{'from':order['status'],'to':data.status})
    await notify(repo,new,tasks)
    return {'order':order_view(new,p)}

@router.post('/orders/{order_id}/approval-link')
async def approval_link(order_id:str,tasks:BackgroundTasks,p=Depends(require('operate'))):
    repo=Repo(p); order=await expire(repo,await repo.one('orders',{'id':order_id}))
    if order['status'] not in ['diagnosis','awaiting','rejected']: raise HTTPException(409,'Orçamento não está em revisão ou aguardando aprovação')
    return await request_approval(repo,order,p,tasks)

@router.post('/orders/{order_id}/payment')
async def payment(order_id:str,data:Payment,tasks:BackgroundTasks,p=Depends(require('finance'))):
    repo=Repo(p); order=await repo.one('orders',{'id':order_id})
    if order['status'] in ['cancelled','rejected','open','diagnosis','awaiting']: raise HTTPException(409,'O orçamento precisa estar aprovado para registrar pagamento')
    paid=rounded(order['paid']+data.amount)
    if paid>order['total']: raise HTTPException(422,'Pagamento maior que o saldo pendente')
    payment={'id':uid(),'amount':rounded(data.amount),'method':data.method,'at':now(),'actor':p['name']}
    new=await commit(repo,order,{'paid':paid,'payments':order.get('payments',[])+[payment]})
    await audit(p,'payment_recorded',f"Pagamento de {money(data.amount)} registrado",order_id,{'before':order['paid'],'after':paid})
    saldo_pendente = new['total'] - new['paid']
    await notify(repo, new, tasks, custom_text=f"Recebemos um pagamento de {money(data.amount)} referente à OS #{new['number']}." + (f" Saldo pendente: {money(saldo_pendente)}." if saldo_pendente > 0 else " O valor total está quitado."), kind='payment')
    return order_view(new,p)

@router.get('/orders/{order_id}/pix')
async def pix_charge(order_id:str,p=Depends(require('finance'))):
    repo=Repo(p); order=await repo.one('orders',{'id':order_id}); company=await repo.one('companies')
    if order['status'] in ['cancelled','rejected','open','diagnosis','awaiting']: raise HTTPException(409,'A ordem precisa estar aprovada para gerar cobrança')
    settings=company.get('payment_settings',{}); key=settings.get('pix_key','')
    if not key: raise HTTPException(422,'Cadastre uma chave Pix em Configurações > Recebimentos')
    amount=rounded(order['total']-order.get('paid',0))
    if amount<=0: raise HTTPException(409,'Esta ordem já está paga')
    return {'order_id':order_id,'number':order['number'],'amount':amount,'pix_key':key,'copy_paste':pix_payload(key,amount,company.get('name','TECH SERVICE')),'mode':'direct'}

async def resolve_public(token):
    if not token or len(token)>100: raise HTTPException(404,'Link inválido')
    hashed=token_hash(token)
    link=await db.approval_links.find_one({'_id':hashed})
    if not link: raise HTTPException(404,'Link inválido ou não está mais disponível')
    p={'id':'customer','name':'Cliente','role':'customer','company_id':link['company_id']}; authorize(p,'approve')
    repo=Repo(p); order=await repo.one('orders',{'id':link['order_id']},required=False)
    if not order or order.get('approval_hash')!=hashed: raise HTTPException(410,'Este link foi substituído ou não está mais disponível')
    expires=link['expires_at'] if link['expires_at'].tzinfo else link['expires_at'].replace(tzinfo=timezone.utc)
    if expires<datetime.now(timezone.utc):
        await expire(repo,order)
        raise HTTPException(410,'Orçamento expirado. Solicite um novo link à empresa.')
    return p,repo,order

@router.get('/public/orders/{token}')
async def public_order(token:str):
    p,repo,order=await resolve_public(token); company=await repo.one('companies')
    return {'company_name':company['name'],'number':order['number'],'item':order['item'],'problem':order['problem'],'diagnosis':order['diagnosis'],'quote':order['quote'],'total':order['total'],'status':order['status'],'expires':order['approval_expires'],'decision':order.get('approval_decision')}

@router.post('/public/orders/{token}/decision')
async def public_decision(token:str,data:Decision,tasks:BackgroundTasks):
    p,repo,order=await resolve_public(token)
    if order['status']!='awaiting' or order.get('approval_decision'): raise HTTPException(409,'Este orçamento já recebeu uma resposta')
    if data.decision=='rejected' and len(data.reason.strip())<3: raise HTTPException(422,'Informe o motivo da recusa')
    decision={'name':data.name,'decision':data.decision,'reason':data.reason,'at':now()}
    
    checkout_url = None
    new_status = data.decision
    if data.decision == 'approved':
        if data.payment_method == 'online':
            try:
                # Create dummy customer for now or retrieve if exists
                customer = await asaas.create_customer(name=data.name, email=order.get('client_email', ''))
                checkout = await asaas.create_checkout(
                    customer_id=customer['id'],
                    value=order['total'],
                    order_id=order['id'],
                    description=f"Ordem de Serviço #{order['number']} - {order['item']}"
                )
                checkout_url = checkout.get('invoiceUrl')
                
                # Save payment record
                await repo.insert('payments', {
                    'order_id': order['id'],
                    'checkout_id': checkout['id'],
                    'amount': order['total'],
                    'status': 'PENDING'
                })
                new_status = 'awaiting_payment'
                
            except Exception as e:
                print("Failed to create Asaas Checkout:", e)
                raise HTTPException(500, 'Falha ao gerar link de pagamento')
        else:
            new_status = 'approved'

    new=await commit(repo,order,{'status':new_status,'approval_decision':decision})
    p['name']=data.name
    await audit(p,'customer_decision',f"Orçamento {'aprovado' if data.decision=='approved' else 'recusado'} por {data.name}"+(f': {data.reason}' if data.reason else ''),order['id'])
    await notify(repo,new,tasks)
    
    return {'status':new['status'],'decision':decision,'checkoutUrl':checkout_url}
