"""BR Code do Pix: formato, CRC e chaves, conferidos contra o exemplo do manual do Banco Central."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'backend'))
import pytest
import pix


def parse(code):
    """Lê o BR Code campo a campo; falha se algum tamanho não bater."""
    fields, i = {}, 0
    while i < len(code):
        tag, size = code[i:i+2], int(code[i+2:i+4])
        fields[tag] = code[i+4:i+4+size]; i += 4 + size
    assert i == len(code)
    return fields


def test_crc_do_exemplo_do_banco_central():
    exemplo = ('00020126580014br.gov.bcb.pix0136123e4567-e12b-12d1-a456-426655440000'
               '5204000053039865802BR5913Fulano de Tal6008BRASILIA62070503***6304')
    assert pix.crc16(exemplo) == '1D3D'


def test_codigo_completo_e_valido():
    code = pix.payload('47284345837', 250, 'TGL Solutions', txid='OS1007', description='OS 1007 Instalação de chuveiro')
    f = parse(code)
    assert code[:-4].endswith('6304') and pix.crc16(code[:-4]) == code[-4:]
    conta = parse(f['26'])
    assert conta == {'00': 'br.gov.bcb.pix', '01': '47284345837', '02': 'OS 1007 Instalacao de chuveiro'}
    assert f['54'] == '250.00' and f['53'] == '986' and f['58'] == 'BR'
    assert f['59'] == 'TGL SOLUTIONS' and f['60'] == 'SAO PAULO'
    assert parse(f['62']) == {'05': 'OS1007'}


def test_descricao_longa_cabe_no_campo_26():
    chave = 'financeiro.da.empresa.com.nome.bem.grande@exemplo.com.br'
    code = pix.payload(chave, 10, 'Empresa', description='x' * 200)
    assert len(parse(code)['26']) <= 99
    assert pix.crc16(code[:-4]) == code[-4:]


def test_nome_com_acento_vira_ascii():
    code = pix.payload('47284345837', 1, 'Manutenção & Serviços São João Ltda')
    assert parse(code)['59'] == 'MANUTENCAO SERVICOS SAO JO'[:25]
    code.encode('ascii')


@pytest.mark.parametrize('kind,key,esperado', [
    ('cpf_cnpj', '472.843.458-37', '47284345837'),
    ('cpf_cnpj', '11.222.333/0001-81', '11222333000181'),
    ('phone', '(11) 98765-4321', '+5511987654321'),
    ('phone', '+55 11 98765-4321', '+5511987654321'),
    ('email', ' Contato@Empresa.com.BR ', 'contato@empresa.com.br'),
    ('random', '123E4567-E89B-12D3-A456-426614174000', '123e4567-e89b-12d3-a456-426614174000'),
])
def test_chaves_normalizadas(kind, key, esperado):
    assert pix.normalize_key(kind, key) == esperado


@pytest.mark.parametrize('kind,key', [
    ('cpf_cnpj', '123.456.789-00'), ('cpf_cnpj', '11111111111'), ('phone', '98765-4321'),
    ('email', 'sem-arroba'), ('random', 'abc'), ('cpf_cnpj', ''),
])
def test_chaves_invalidas(kind, key):
    with pytest.raises(pix.PixKeyError):
        pix.normalize_key(kind, key)
