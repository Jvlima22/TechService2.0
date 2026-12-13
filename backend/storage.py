import os, io, logging, secrets
from fastapi import APIRouter, Depends, UploadFile, File, HTTPException, Response
from gridfs.errors import NoFile
from motor.motor_asyncio import AsyncIOMotorGridFSBucket
from core import db, database, Repo, require, uid, audit
router=APIRouter(prefix='/api')
log=logging.getLogger(__name__)

# Arquivos (fotos de perfil, logo e anexos) ficam no próprio MongoDB via GridFS.
# Antes eram enviados ao armazenamento da Emergent, cuja chave foi desativada.
# A Vercel limita o corpo da requisição a 4,5 MB, por isso o limite de 4 MB.
MAX_BYTES=4*1024*1024
# Criado só na hora do uso: criar no import prende o cliente do Mongo ao loop
# do import, e a Vercel inicia o app em outro loop (RuntimeError na subida).
def bucket():
    return AsyncIOMotorGridFSBucket(database(),bucket_name='files')

async def init_storage(force=False):
    await db['files.files'].create_index('filename')

async def put_object(path,data,mime):
    async for old in bucket().find({'filename':path}):
        await bucket().delete(old._id)
    await bucket().upload_from_stream(path,data,metadata={'contentType':mime})
    return path

async def remove_object(path):
    if not path:return
    async for old in bucket().find({'filename':path}):
        await bucket().delete(old._id)

def storage_error(e,msg):
    # O Atlas grátis tem 512 MB; cheio, ele recusa gravações com "space quota".
    if 'space quota' in str(e).lower():
        return HTTPException(507,'O espaço de armazenamento do banco acabou. Remova fotos antigas ou aumente o plano do MongoDB.')
    log.exception('Falha ao gravar arquivo')
    return HTTPException(503,msg)

async def get_object(path):
    try:
        stream=await bucket().open_download_stream_by_name(path)
    except NoFile:
        raise FileNotFoundError(path)
    return await stream.read()

def check_image(mime,data,label):
    if not {'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}.get(mime): raise HTTPException(422,f'Use {label} JPG, PNG ou WebP')
    if not data or len(data)>MAX_BYTES: raise HTTPException(422,'A imagem deve ter até 4 MB')
    valid=(mime=='image/jpeg' and data.startswith(b'\xff\xd8\xff')) or (mime=='image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or (mime=='image/webp' and data[:4]==b'RIFF' and data[8:12]==b'WEBP')
    if not valid: raise HTTPException(422,'O conteúdo não corresponde ao formato da imagem')
    return {'image/jpeg':'jpg','image/png':'png','image/webp':'webp'}[mime]

async def serve(path,mime,missing):
    try: content=await get_object(path)
    except FileNotFoundError: raise HTTPException(404,missing)
    return Response(content,media_type=mime,headers={'Cache-Control':'private, no-store','X-Content-Type-Options':'nosniff'})

# Cada pessoa troca a própria foto em "Meu perfil": basta estar logada (read).
@router.post('/profile/avatar')
async def upload_profile_avatar(file:UploadFile=File(...),p=Depends(require('read'))):
    mime=file.content_type
    data=await file.read(MAX_BYTES+1)
    ext=check_image(mime,data,'uma imagem')
    path=f"profiles/{p['company_id']}/{p['id']}.{ext}"
    try: path=await put_object(path,data,mime)
    except Exception as e: raise storage_error(e,'Armazenamento indisponível. Tente novamente.')
    repo=Repo(p);version=uid()
    previous=(await repo.one('users',{'id':p['id']},required=False) or {}).get('profile_image_path')
    await repo.update('users',{'id':p['id']},{'profile_image_path':path,'profile_image_type':mime,'profile_image_version':version})
    if p.get('role')=='admin':
        # Novo logo, novo endereço público: e-mails antigos não passam a mostrar o logo novo por engano de cache.
        await repo.update('companies',{},{'logo_path':path,'logo_type':mime,'logo_version':version,'logo_public_id':secrets.token_urlsafe(18)})
    if previous and previous!=path:
        try: await remove_object(previous)
        except Exception: log.exception('Falha ao apagar imagem antiga')
    await audit(p,'profile_image_updated','Imagem de perfil atualizada')
    return {'ok':True,'profile_image_url':f'/api/profile/avatar?v={version}'}

# Logo da empresa na barra lateral: é a imagem que o administrador envia em "Meu perfil".
# Empresas cujo administrador enviou a foto antes desta regra usam essa foto já existente.
async def company_logo(repo,company):
    if company.get('logo_path'): return company['logo_path'],company.get('logo_type','image/png'),company.get('logo_version','1')
    admin=await db.users.find_one({'company_id':company['company_id'],'role':'admin','profile_image_path':{'$exists':True,'$ne':''}},{'_id':0},sort=[('created_at',1)])
    if admin: return admin['profile_image_path'],admin.get('profile_image_type','image/jpeg'),admin.get('profile_image_version','1')
    return None

async def email_logo_url(company):
    """Endereço público do logo da empresa para os e-mails, ou '' se não houver logo.

    O e-mail é aberto fora do sistema, sem login. Por isso o logo sai por um código
    aleatório guardado na empresa, que não revela ID de empresa nem de usuário."""
    base=(os.environ.get('APP_URL') or os.environ.get('FRONTEND_URL') or '').rstrip('/')
    if not base or not company or not await company_logo(None,company): return ''
    token=company.get('logo_public_id')
    if not token:
        token=secrets.token_urlsafe(18)
        await db.companies.update_one({'company_id':company['company_id'],'logo_public_id':{'$exists':False}},{'$set':{'logo_public_id':token}})
        token=(await db.companies.find_one({'company_id':company['company_id']},{'logo_public_id':1})).get('logo_public_id',token)
    return f"{base}/api/public/logo/{token}"

def email_square(data):
    """Logo em 160x160 sobre fundo branco, para caber na moldura do e-mail sem distorcer."""
    from PIL import Image, ImageOps
    im=ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert('RGBA')
    side=160;pad=14;im.thumbnail((side-2*pad,side-2*pad),Image.LANCZOS)
    out=Image.new('RGBA',(side,side),(255,255,255,255));out.alpha_composite(im,((side-im.width)//2,(side-im.height)//2))
    buf=io.BytesIO();out.convert('RGB').save(buf,'PNG',optimize=True);return buf.getvalue()

@router.get('/public/logo/{token}')
async def public_logo(token:str):
    company=await db.companies.find_one({'logo_public_id':token},{'_id':0}) if 8<=len(token)<=64 else None
    logo=await company_logo(None,company) if company else None
    if not logo: raise HTTPException(404,'Logo não encontrado')
    try: content=await get_object(logo[0])
    except FileNotFoundError: raise HTTPException(404,'Logo não encontrado')
    try: content,mime=email_square(content),'image/png'
    except Exception: log.exception('Falha ao ajustar logo para e-mail');mime=logo[1]
    return Response(content,media_type=mime,headers={'Cache-Control':'public, max-age=86400','X-Content-Type-Options':'nosniff'})

@router.get('/company/logo')
async def download_company_logo(p=Depends(require('read'))):
    repo=Repo(p);company=await repo.one('companies',required=False)
    logo=await company_logo(repo,company) if company else None
    if not logo: raise HTTPException(404,'Logo não configurado')
    return await serve(logo[0],logo[1],'Logo não configurado')

@router.get('/profile/avatar')
async def download_profile_avatar(p=Depends(require('read'))):
    user=await Repo(p).one('users',{'id':p['id']},required=False)
    if not user or not user.get('profile_image_path'): raise HTTPException(404,'Imagem de perfil não configurada')
    return await serve(user['profile_image_path'],user.get('profile_image_type','image/jpeg'),'Imagem de perfil não configurada')

@router.post('/orders/{order_id}/attachments')
async def upload(order_id:str,file:UploadFile=File(...),p=Depends(require('operate'))):
    repo=Repo(p);await repo.one('orders',{'id':order_id})
    mime=file.content_type
    data=await file.read(MAX_BYTES+1)
    ext=check_image(mime,data,'fotos')
    path=f"uploads/{p['company_id']}/{order_id}/{uid()}.{ext}"
    try:path=await put_object(path,data,mime)
    except Exception as e:raise storage_error(e,'Armazenamento indisponível. A foto não foi salva; tente novamente.')
    record=await repo.insert('attachments',{'order_id':order_id,'storage_path':path,'name':(file.filename or 'foto')[:200],'content_type':mime,'size':len(data),'is_deleted':False})
    await audit(p,'attachment_added',f"Foto {record['name']} anexada",order_id);return record

@router.get('/attachments/{attachment_id}')
async def download(attachment_id:str,p=Depends(require('read'))):
    f=await Repo(p).one('attachments',{'id':attachment_id,'is_deleted':False})
    return await serve(f['storage_path'],f['content_type'],'Foto não encontrada')

@router.delete('/attachments/{attachment_id}')
async def delete(attachment_id:str,p=Depends(require('operate'))):
    repo=Repo(p);f=await repo.one('attachments',{'id':attachment_id,'is_deleted':False});await repo.update('attachments',{'id':attachment_id},{'is_deleted':True})
    try: await remove_object(f.get('storage_path'))
    except Exception: log.exception('Falha ao apagar arquivo do anexo')
    await audit(p,'attachment_removed',f"Foto {f['name']} removida",f['order_id']);return {'ok':True}
