"""Copia as fotos do armazenamento antigo (Emergent) para o armazenamento S3 configurado.

Uso, na raiz do projeto, com o backend/.env contendo MONGO_URL, DB_NAME, EMERGENT_LLM_KEY e as variáveis S3_*:

    python backend/scripts/migrate_storage.py            # simulação: só conta o que seria copiado
    python backend/scripts/migrate_storage.py --apply    # copia e atualiza os registros

Idempotente: registros já migrados (storage_backend == "s3") são ignorados, então pode rodar de novo após uma falha.
O arquivo no Emergent não é apagado.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import storage  # noqa: E402
from core import db  # noqa: E402


async def migrate(apply):
    target = storage.backend('s3')
    legacy = storage.backend(storage.LEGACY)
    done = failed = pending = 0
    jobs = [
        ('attachments', {'storage_backend': {'$in': [None, storage.LEGACY]}, 'storage_path': {'$exists': True}}, 'storage_path', 'storage_backend', 'content_type'),
        ('users', {'profile_image_path': {'$nin': [None, '']}, 'profile_image_backend': {'$in': [None, storage.LEGACY]}}, 'profile_image_path', 'profile_image_backend', 'profile_image_type'),
    ]
    for collection, query, path_field, backend_field, type_field in jobs:
        async for record in db[collection].find(query, {'_id': 0}):
            pending += 1
            if not apply:
                continue
            try:
                content = await legacy.get(record[path_field])
                await target.put(record[path_field], content, record.get(type_field) or 'image/jpeg')
                await db[collection].update_one({'company_id': record['company_id'], 'id': record['id']}, {'$set': {backend_field: 's3'}})
                done += 1
            except Exception as error:
                failed += 1
                print(f'Falha em {collection}/{record.get("id")}: {error}')
    print(f'{pending} arquivos no Emergent' + (f'; {done} copiados, {failed} falharam' if apply else ' (simulação; use --apply para copiar)'))
    return failed


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--apply', action='store_true')
    sys.exit(1 if asyncio.run(migrate(parser.parse_args().apply)) else 0)
