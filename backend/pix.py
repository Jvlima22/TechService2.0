"""Pix "copia e cola" (BR Code estático) no padrão do Banco Central.

O app do banco lê o código e abre o pagamento com o valor, o nome de quem recebe
(buscado pela chave), a descrição curta e o identificador da cobrança. O código só é
aceito se cada campo tiver o tamanho certo e o CRC16 final bater; por isso tudo aqui
passa por ASCII sem acento e respeita os limites do manual do BR Code.
"""
import re
import unicodedata


class PixKeyError(ValueError):
    pass


def tlv(tag: str, value: str) -> str:
    return f'{tag}{len(value):02d}{value}'


def ascii_text(value: str, limit: int, allowed: str = r'[^A-Za-z0-9 \-.#/]') -> str:
    plain = unicodedata.normalize('NFKD', value or '').encode('ascii', 'ignore').decode('ascii')
    plain = re.sub(allowed, ' ', plain)
    return re.sub(r'\s+', ' ', plain).strip()[:limit].strip()


def _digits(value: str) -> str:
    return re.sub(r'\D', '', value or '')


def _cpf_ok(d: str) -> bool:
    if len(d) != 11 or d == d[0] * 11: return False
    for size in (9, 10):
        total = sum(int(d[i]) * (size + 1 - i) for i in range(size))
        if (total * 10 % 11) % 10 != int(d[size]): return False
    return True


def _cnpj_ok(d: str) -> bool:
    if len(d) != 14 or d == d[0] * 14: return False
    for size, weights in ((12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]), (13, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2])):
        rest = sum(int(d[i]) * weights[i] for i in range(size)) % 11
        if (0 if rest < 2 else 11 - rest) != int(d[size]): return False
    return True


def normalize_key(kind: str, key: str) -> str:
    """Deixa a chave no formato que o diretório do Pix usa; recusa chave inválida."""
    key = (key or '').strip()
    if not key: raise PixKeyError('Cadastre uma chave Pix em Configurações > Recebimentos')
    if kind == 'cpf_cnpj':
        d = _digits(key)
        if _cpf_ok(d) or _cnpj_ok(d): return d
        raise PixKeyError('A chave Pix cadastrada não é um CPF ou CNPJ válido. Confira em Configurações > Recebimentos')
    if kind == 'phone':
        d = _digits(key)
        if len(d) in (10, 11): d = '55' + d
        if d.startswith('55') and len(d) in (12, 13): return '+' + d
        raise PixKeyError('A chave Pix de celular precisa ter DDD e número, como (11) 98765-4321')
    if kind == 'email':
        email = key.lower()
        if re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email) and len(email) <= 77: return email
        raise PixKeyError('A chave Pix de e-mail cadastrada não é válida')
    if kind == 'random':
        uuid = key.lower()
        if re.fullmatch(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}', uuid): return uuid
        raise PixKeyError('A chave Pix aleatória precisa ter o formato 123e4567-e89b-12d3-a456-426614174000')
    raise PixKeyError('Tipo de chave Pix desconhecido')


def crc16(payload: str) -> str:
    crc = 0xFFFF
    for byte in payload.encode('ascii'):
        crc ^= byte << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return f'{crc:04X}'


def payload(key: str, amount: float, merchant: str, city: str = 'SAO PAULO', txid: str = '***', description: str = '') -> str:
    """Monta o BR Code. `key` já deve vir de normalize_key."""
    account = tlv('00', 'br.gov.bcb.pix') + tlv('01', key)
    # O campo 26 inteiro cabe em 99 caracteres; a descrição usa o que sobra da chave.
    room = 99 - len(account) - 4
    info = ascii_text(description, room) if room > 0 else ''
    if info: account += tlv('02', info)
    txid = re.sub(r'[^A-Za-z0-9]', '', txid or '')[:25] or '***'
    body = ('000201'
            + tlv('26', account)
            + '52040000' + '5303986'
            + (tlv('54', f'{amount:.2f}') if amount and amount > 0 else '')
            + '5802BR'
            + tlv('59', ascii_text(merchant, 25).upper() or 'RECEBEDOR')
            + tlv('60', ascii_text(city, 15).upper() or 'SAO PAULO')
            + tlv('62', tlv('05', txid))
            + '6304')
    return body + crc16(body)
