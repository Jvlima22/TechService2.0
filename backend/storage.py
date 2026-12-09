"""Armazenamento de fotos (anexos de OS e foto de perfil).

Dois provedores:
- "s3": qualquer serviço compatível com S3 (Supabase Storage, Cloudflare R2, AWS S3, Backblaze B2). É o padrão quando S3_BUCKET existe.
- "emergent": o armazenamento antigo da plataforma Emergent, mantido só para ler arquivos já enviados até a migração
  (veja backend/scripts/migrate_storage.py).

Cada registro guarda em "storage_backend" onde o arquivo está; registros antigos sem o campo estão no Emergent.
Os arquivos são privados: o download sempre passa pela API, que confere o login e a empresa.
"""
import asyncio
import logging
import os

import httpx
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from core import Repo, audit, require, uid

router = APIRouter(prefix='/api')
LEGACY = 'emergent'
IMAGE_TYPES = {'image/jpeg': 'jpg', 'image/png': 'png', 'image/webp': 'webp'}


def app_prefix():
    return os.environ.get('STORAGE_APP_NAME', 'techservice').strip('/') or 'techservice'


def active_backend():
    configured = os.environ.get('STORAGE_BACKEND', '').strip().lower()
    if configured:
        return configured
    if os.environ.get('S3_BUCKET'):
        return 's3'
    if os.environ.get('EMERGENT_LLM_KEY'):
        return LEGACY
    return ''


def configured():
    return bool(active_backend())


class S3Storage:
    name = 's3'

    def __init__(self):
        import boto3
        from botocore.config import Config
        self.bucket = os.environ['S3_BUCKET']
        self.client = boto3.client(
            's3',
            endpoint_url=os.environ.get('S3_ENDPOINT_URL') or None,
            region_name=os.environ.get('S3_REGION') or 'auto',
            aws_access_key_id=os.environ.get('S3_ACCESS_KEY_ID'),
            aws_secret_access_key=os.environ.get('S3_SECRET_ACCESS_KEY'),
            config=Config(signature_version='s3v4', s3={'addressing_style': os.environ.get('S3_ADDRESSING_STYLE', 'path')}),
        )

    async def put(self, path, data, content_type):
        await asyncio.to_thread(self.client.put_object, Bucket=self.bucket, Key=path, Body=data, ContentType=content_type)
        return path

    async def get(self, path):
        def read():
            return self.client.get_object(Bucket=self.bucket, Key=path)['Body'].read()
        return await asyncio.to_thread(read)


class EmergentStorage:
    """Armazenamento legado do Emergent. Só leitura é esperada após a migração."""
    name = LEGACY

    def __init__(self):
        base = (os.environ.get('INTEGRATION_PROXY_URL') or '').strip() or 'https://integrations.emergentagent.com'
        self.url = base.rstrip('/') + '/objstore/api/v1/storage'
        self.key = None
        self.lock = asyncio.Lock()

    async def init(self, force=False):
        async with self.lock:
            if self.key and not force:
                return self.key
            if not os.environ.get('EMERGENT_LLM_KEY'):
                raise RuntimeError('EMERGENT_LLM_KEY não configurada')
            async with httpx.AsyncClient(timeout=30) as http:
                r = await http.post(f'{self.url}/init', json={'emergent_key': os.environ['EMERGENT_LLM_KEY']})
                r.raise_for_status()
                self.key = r.json()['storage_key']
                return self.key

    async def request(self, method, path, **kwargs):
        key = await self.init()
        headers = kwargs.pop('headers', {})
        async with httpx.AsyncClient(timeout=90) as http:
            r = await http.request(method, f'{self.url}/objects/{path}', headers={**headers, 'X-Storage-Key': key}, **kwargs)
            if r.status_code == 404:
                key = await self.init(True)
                r = await http.request(method, f'{self.url}/objects/{path}', headers={**headers, 'X-Storage-Key': key}, **kwargs)
            r.raise_for_status()
            return r

    async def put(self, path, data, content_type):
        r = await self.request('PUT', path, content=data, headers={'Content-Type': content_type})
        return r.json()['path']

    async def get(self, path):
        return (await self.request('GET', path)).content


_backends = {}


def backend(name=None):
    name = name or active_backend()
    if not name:
        raise RuntimeError('Nenhum armazenamento configurado (defina S3_BUCKET)')
    if name not in _backends:
        if name == 's3':
            _backends[name] = S3Storage()
        elif name == LEGACY:
            _backends[name] = EmergentStorage()
        else:
            raise RuntimeError(f'Armazenamento desconhecido: {name}')
    return _backends[name]


def reset_backends():
    _backends.clear()


async def save(path, data, content_type):
    store = backend()
    return store.name, await store.put(path, data, content_type)


async def load(record_backend, path):
    return await backend(record_backend or LEGACY).get(path)


async def read_image(file, limit):
    mime = file.content_type
    if mime not in IMAGE_TYPES:
        raise HTTPException(422, 'Use uma imagem JPG, PNG ou WebP')
    data = await file.read(limit + 1)
    if not data or len(data) > limit:
        raise HTTPException(422, f'A imagem deve ter até {limit // (1024 * 1024)} MB')
    valid = (mime == 'image/jpeg' and data.startswith(b'\xff\xd8\xff')) or (mime == 'image/png' and data.startswith(b'\x89PNG\r\n\x1a\n')) or (mime == 'image/webp' and data[:4] == b'RIFF' and data[8:12] == b'WEBP')
    if not valid:
        raise HTTPException(422, 'O conteúdo do arquivo não corresponde ao formato da imagem')
    return mime, data


PRIVATE_HEADERS = {'Cache-Control': 'private, no-store', 'X-Content-Type-Options': 'nosniff'}


@router.post('/profile/avatar')
async def upload_profile_avatar(file: UploadFile = File(...), p=Depends(require('operate'))):
    mime, data = await read_image(file, 5 * 1024 * 1024)
    path = f"{app_prefix()}/profiles/{p['company_id']}/{p['id']}.{IMAGE_TYPES[mime]}"
    try:
        store, stored = await save(path, data, mime)
    except Exception:
        logging.exception('Falha ao salvar foto de perfil')
        raise HTTPException(503, 'Armazenamento indisponível. Tente novamente.')
    await Repo(p).update('users', {'id': p['id']}, {'profile_image_path': stored, 'profile_image_type': mime, 'profile_image_backend': store})
    await audit(p, 'profile_image_updated', 'Imagem de perfil atualizada')
    return {'ok': True, 'profile_image_url': '/api/profile/avatar'}


@router.get('/profile/avatar')
async def download_profile_avatar(p=Depends(require('read'))):
    user = await Repo(p).one('users', {'id': p['id']}, required=False)
    if not user or not user.get('profile_image_path'):
        raise HTTPException(404, 'Imagem de perfil não configurada')
    try:
        content = await load(user.get('profile_image_backend'), user['profile_image_path'])
    except Exception:
        logging.exception('Falha ao carregar foto de perfil')
        raise HTTPException(503, 'Não foi possível carregar a imagem de perfil')
    return Response(content, media_type=user.get('profile_image_type', 'image/jpeg'), headers=PRIVATE_HEADERS)


@router.post('/orders/{order_id}/attachments')
async def upload(order_id: str, file: UploadFile = File(...), p=Depends(require('operate'))):
    repo = Repo(p)
    await repo.one('orders', {'id': order_id})
    mime, data = await read_image(file, 10 * 1024 * 1024)
    path = f"{app_prefix()}/uploads/{p['company_id']}/{order_id}/{uid()}.{IMAGE_TYPES[mime]}"
    try:
        store, stored = await save(path, data, mime)
    except Exception:
        logging.exception('Falha ao salvar anexo')
        raise HTTPException(503, 'Armazenamento indisponível. A foto não foi salva; tente novamente.')
    record = await repo.insert('attachments', {'order_id': order_id, 'storage_path': stored, 'storage_backend': store, 'name': (file.filename or 'foto')[:200], 'content_type': mime, 'size': len(data), 'is_deleted': False})
    await audit(p, 'attachment_added', f"Foto {record['name']} anexada", order_id)
    return record


@router.get('/attachments/{attachment_id}')
async def download(attachment_id: str, p=Depends(require('read'))):
    f = await Repo(p).one('attachments', {'id': attachment_id, 'is_deleted': False})
    try:
        content = await load(f.get('storage_backend'), f['storage_path'])
    except Exception:
        logging.exception('Falha ao carregar anexo')
        raise HTTPException(503, 'Não foi possível carregar a foto')
    return Response(content, media_type=f['content_type'], headers=PRIVATE_HEADERS)


@router.delete('/attachments/{attachment_id}')
async def delete(attachment_id: str, p=Depends(require('operate'))):
    repo = Repo(p)
    f = await repo.one('attachments', {'id': attachment_id, 'is_deleted': False})
    await repo.update('attachments', {'id': attachment_id}, {'is_deleted': True})
    await audit(p, 'attachment_removed', f"Foto {f['name']} removida", f['order_id'])
    return {'ok': True}
