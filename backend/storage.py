import io
import os
import asyncio
import logging
import httpx
from bson.binary import Binary
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Response
from core import db, Repo, require, uid, audit, now
router=APIRouter(prefix='/api')
log=logging.getLogger('storage')

# Fotos e imagens ficam no próprio MongoDB (coleção "files"), sem depender de serviço externo.
# Cada arquivo é reduzido antes de salvar para caber folgado no banco: fotos de OS até 1600 px,
# imagens de perfil até 512 px. Limite de um documento no MongoDB: 16 MB; os envios aceitos têm até 10 MB.
AVATAR_SIDE=512
PHOTO_SIDE=1600

class Stored:
    def __init__(self,path,content=b''): self.path=path; self.content=content
    def json(self): return {'path':self.path}

def shrink(data,mime,max_side):
    """Reduz a imagem mantendo o formato. Se falhar ou não ficar menor, devolve a original."""
    try:
        from PIL import Image, ImageOps
        im=Image.open(io.BytesIO(data))
        if max(im.size)<=max_side and len(data)<=700_000: return data
        im=ImageOps.exif_transpose(im); im.thumbnail((max_side,max_side))
        fmt={'image/jpeg':'JPEG','image/png':'PNG','image/webp':'WEBP'}[mime]
        if fmt=='JPEG' and im.mode not in ('RGB','L'): im=im.convert('RGB')
        out=io.BytesIO(); im.save(out,fmt,**({'optimize':True} if fmt=='PNG' else {'quality':85,'optimize':True}))
        small=out.getvalue()
        return small if len(small)<len(data) else data
    except Exception:
        log.exception('Falha ao reduzir imagem; salvando a original'); return data

# Arquivos antigos que ficaram no armazenamento da Emergent: só leitura, enquanto a chave existir.
LEGACY_URL=((os.environ.get('INTEGRATION_PROXY_URL') or '').strip() or 'https://integrations.emergentagent.com').rstrip('/')+'/objstore/api/v1/storage'
legacy_key=None
lock=asyncio.Lock()
async def legacy_get(path):
    global legacy_key
    async with httpx.AsyncClient(timeout=30) as http:
        async with lock:
            if not legacy_key:
                r=await http.post(f'{LEGACY_URL}/init',json={'emergent_key':os.environ.get('EMERGENT_LLM_KEY')});r.raise_for_status();legacy_key=r.json()['storage_key']
        r=await http.get(f'{LEGACY_URL}/objects/{path}',headers={'X-Storage-Key':legacy_key});r.raise_for_status();return r.content

async def storage_request(method,path,content=None,headers=None,company_id=''):
    if method=='PUT':
        await db.files.replace_one({'_id':path},{'_id':path,'data':Binary(content),'content_type':(headers or {}).get('Content-Type',''),'size':len(content),'company_id':company_id,'created_at':now()},upsert=True)
        return Stored(path)
    doc=await db.files.find_one({'_id':path})
    if doc: return Stored(path,bytes(doc['data']))
    if os.environ.get('EMERGENT_LLM_KEY'):
        try: return Stored(path,await legacy_get(path))
        except Exception: log.exception('Arquivo %s não encontrado no MongoDB e o armazenamento antigo falhou',path); raise
    raise FileNotFoundError(path)

@router.post('/profile/avatar')
async def upload_profile_avatar(file:UploadFile=File(...),p=Depends(require('operate'))):
    mime=file.content_type
    ext={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}.get(mime)
    if not ext: raise HTTPException(422,'Use uma imagem JPG, PNG ou WebP')
    data=await file.read(5*1024*1024+1)
    if not data or len(data)>5*1024*1024: raise HTTPException(422,'A imagem deve ter até 5 MB')
    valid=(mime=='image/jpeg' and data.startswith(b'\xff\xd8\xff')) or (mime=='image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or (mime=='image/webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP')
    if not valid: raise HTTPException(422,'O conteúdo não corresponde ao formato da imagem')
    data=shrink(data,mime,AVATAR_SIDE)
    path=f"{os.environ.get('STORAGE_APP_NAME','techservice')}/profiles/{p['company_id']}/{p['id']}.{ext}"
    try: r=await storage_request('PUT',path,content=data,headers={'Content-Type':mime},company_id=p['company_id'])
    except Exception: log.exception('Falha ao salvar imagem de perfil'); raise HTTPException(503,'Armazenamento indisponível. Tente novamente.')
    repo=Repo(p);version=uid()
    await repo.update('users',{'id':p['id']},{'profile_image_path':r.json()['path'],'profile_image_type':mime,'profile_image_version':version})
    if p.get('role')=='admin':
        await repo.update('companies',{},{'logo_path':r.json()['path'],'logo_type':mime,'logo_version':version})
    await audit(p,'profile_image_updated','Imagem de perfil atualizada')
    return {'ok':True,'profile_image_url':f'/api/profile/avatar?v={version}'}

# Logo da empresa na barra lateral: é a imagem que o administrador envia em "Meu perfil".
# Empresas cujo administrador enviou a foto antes desta regra usam essa foto já existente.
async def company_logo(repo,company):
    if company.get('logo_path'): return company['logo_path'],company.get('logo_type','image/png'),company.get('logo_version','1')
    admin=await db.users.find_one({'company_id':company['company_id'],'role':'admin','profile_image_path':{'$exists':True,'$ne':''}},{'_id':0},sort=[('created_at',1)])
    if admin: return admin['profile_image_path'],admin.get('profile_image_type','image/jpeg'),admin.get('profile_image_version','1')
    return None

@router.get('/company/logo')
async def download_company_logo(p=Depends(require('read'))):
    repo=Repo(p);company=await repo.one('companies',required=False)
    logo=await company_logo(repo,company) if company else None
    if not logo: raise HTTPException(404,'Logo não configurado')
    try: r=await storage_request('GET',logo[0])
    except Exception: raise HTTPException(503,'Não foi possível carregar o logo')
    return Response(r.content,media_type=logo[1],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

@router.get('/profile/avatar')
async def download_profile_avatar(p=Depends(require('read'))):
    user=await Repo(p).one('users',{'id':p['id']},required=False)
    if not user or not user.get('profile_image_path'): raise HTTPException(404,'Imagem de perfil não configurada')
    try: r=await storage_request('GET',user['profile_image_path'])
    except Exception: raise HTTPException(503,'Não foi possível carregar a imagem de perfil')
    return Response(r.content,media_type=user.get('profile_image_type','image/jpeg'),headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

@router.post('/orders/{order_id}/attachments')
async def upload(order_id:str,file:UploadFile=File(...),p=Depends(require('operate'))):
    repo=Repo(p);await repo.one('orders',{'id':order_id})
    mime=file.content_type;ext={'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}.get(mime)
    if not ext:raise HTTPException(422,'Use fotos JPG, PNG ou WebP')
    data=await file.read(10*1024*1024+1)
    if not data or len(data)>10*1024*1024:raise HTTPException(422,'A foto deve ter até 10 MB')
    valid=(mime=='image/jpeg' and data.startswith(b'\xff\xd8\xff')) or (mime=='image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or (mime=='image/webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP')
    if not valid:raise HTTPException(422,'O conteúdo do arquivo não corresponde ao formato da imagem')
    data=shrink(data,mime,PHOTO_SIDE)
    path=f"{os.environ.get('STORAGE_APP_NAME','techservice')}/uploads/{p['company_id']}/{order_id}/{uid()}.{ext}"
    try:r=await storage_request('PUT',path,content=data,headers={'Content-Type':mime},company_id=p['company_id'])
    except Exception:log.exception('Falha ao salvar foto da OS'); raise HTTPException(503,'Armazenamento indisponível. A foto não foi salva; tente novamente.')
    record=await repo.insert('attachments',{'order_id':order_id,'storage_path':r.json()['path'],'name':(file.filename or 'foto')[:200],'content_type':mime,'size':len(data),'is_deleted':False})
    await audit(p,'attachment_added',f"Foto {record['name']} anexada",order_id);return record

@router.get('/attachments/{attachment_id}')
async def download(attachment_id:str,p=Depends(require('read'))):
    f=await Repo(p).one('attachments',{'id':attachment_id,'is_deleted':False})
    try:r=await storage_request('GET',f['storage_path'])
    except Exception:raise HTTPException(503,'Não foi possível carregar a foto')
    return Response(r.content,media_type=f['content_type'],headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

@router.delete('/attachments/{attachment_id}')
async def delete(attachment_id:str,p=Depends(require('operate'))):
    repo=Repo(p);f=await repo.one('attachments',{'id':attachment_id,'is_deleted':False});await repo.update('attachments',{'id':attachment_id},{'is_deleted':True});await audit(p,'attachment_removed',f"Foto {f['name']} removida",f['order_id']);return {'ok':True}
