"""Mede a qualidade da sugestão de orçamento com OS reais já entregues, antes de liberar a IA para os clientes.

Para cada OS, a IA recebe só o que o técnico tinha na abertura (item, campos, defeito e fotos), sem o diagnóstico e o
orçamento reais. A sugestão é então comparada com o orçamento que o cliente aprovou.

Uso, na raiz do projeto, com backend/.env contendo MONGO_URL, DB_NAME e ANTHROPIC_API_KEY:

    python backend/scripts/avaliar_ia.py --empresa <company_id> --limite 30
    python backend/scripts/avaliar_ia.py --empresa <company_id> --limite 30 --modelo claude-sonnet-5-5

Só lê o banco: não grava nada e não consome a cota da empresa. Custa centavos de dólar por rodada com o Haiku 5.5
(cerca de US$ 0,002 por OS). O resultado completo vai para avaliacao-ia-<modelo>.json, para comparar modelos.

Limitação: o histórico de preços inclui OS posteriores à avaliada, então os preços ficam um pouco mais fáceis de
acertar do que no uso real.
"""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import ai  # noqa: E402
from core import Repo  # noqa: E402

DONE = ['completed', 'delivered']


def same_item(actual, suggested):
    a, s = ai.words(actual), ai.words(suggested)
    return bool(a) and len(a & s) / len(a) >= 0.5


def compare(real, suggestion):
    matched, price_hits = 0, 0
    used = set()
    for line in real['quote']:
        hit = next((i for i, s in enumerate(suggestion['lines']) if i not in used and same_item(line['description'], s['description'])), None)
        if hit is None:
            continue
        used.add(hit)
        matched += 1
        price_hits += round(float(line['unit_price']), 2) == suggestion['lines'][hit]['unit_price']
    total = sum(l['quantity'] * l['unit_price'] for l in suggestion['lines'])
    return {
        'itens_reais': len(real['quote']),
        'itens_encontrados': matched,
        'precos_certos': price_hits,
        'itens_a_mais': len(suggestion['lines']) - len(used),
        'total_real': real['total'],
        'total_sugerido': round(total, 2),
        'total_ate_15pct': bool(real['total']) and abs(total - real['total']) <= 0.15 * real['total'],
        'confianca': suggestion['confidence'],
    }


async def evaluate(company_id, limit, model):
    import anthropic
    repo = Repo({'company_id': company_id})
    company = await repo.one('companies')
    orders = [o for o in await repo.find('orders', {'status': {'$in': DONE}}, limit=limit * 3) if o.get('quote')][:limit]
    if not orders:
        sys.exit('Nenhuma OS concluída com orçamento nessa empresa.')
    client = anthropic.AsyncAnthropic(timeout=60.0, max_retries=2)
    results = []
    for o in orders:
        blind = {**o, 'diagnosis': '', 'quote': []}
        content, history = await ai.quote_request(repo, company, blind)
        response = await client.messages.create(
            model=model, max_tokens=8000, system=ai.QUOTE_SYSTEM, messages=[{'role': 'user', 'content': content}],
            output_config={'effort': 'medium', 'format': {'type': 'json_schema', 'schema': ai.QUOTE_SCHEMA}},
        )
        text = next((b.text for b in response.content if b.type == 'text'), None)
        if response.stop_reason != 'end_turn' or not text:
            results.append({'os': o['number'], 'erro': response.stop_reason})
            continue
        suggestion = ai.clean_quote(json.loads(text), {h['median_price'] for h in history})
        row = {'os': o['number'], 'item': o['item'], **compare(o, suggestion), 'diagnostico_real': o['diagnosis'], 'diagnostico_ia': suggestion['diagnosis'],
               'tokens': {'entrada': response.usage.input_tokens, 'saida': response.usage.output_tokens}}
        results.append(row)
        print(f"OS #{row['os']:<6} itens {row['itens_encontrados']}/{row['itens_reais']}  preços certos {row['precos_certos']}  a mais {row['itens_a_mais']}  total {'ok' if row['total_ate_15pct'] else 'fora'}  ({row['confianca']})")
    ok = [r for r in results if 'erro' not in r]
    real_items = sum(r['itens_reais'] for r in ok) or 1
    found = sum(r['itens_encontrados'] for r in ok)
    tokens_in = sum(r['tokens']['entrada'] for r in ok)
    tokens_out = sum(r['tokens']['saida'] for r in ok)
    print(f"\nModelo {model}: {len(ok)} OS avaliadas, {len(results) - len(ok)} com erro")
    print(f"Itens do orçamento real encontrados: {found / real_items:.0%}")
    print(f"Preço exato nos itens encontrados: {sum(r['precos_certos'] for r in ok) / (found or 1):.0%}")
    print(f"Total dentro de 15% do real: {sum(r['total_ate_15pct'] for r in ok) / (len(ok) or 1):.0%}")
    print(f"Itens sugeridos que não estavam no orçamento real: {sum(r['itens_a_mais'] for r in ok)}")
    print(f"Tokens: {tokens_in} de entrada e {tokens_out} de saída (inclui o raciocínio do modelo)")
    out = Path(f'avaliacao-ia-{model}.json')
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2))
    print(f'Detalhes, com diagnóstico real e da IA lado a lado: {out}')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--empresa', required=True, help='company_id da empresa avaliada')
    parser.add_argument('--limite', type=int, default=30)
    parser.add_argument('--modelo', default=os.environ.get('AI_MODEL') or ai.DEFAULT_MODEL)
    args = parser.parse_args()
    asyncio.run(evaluate(args.empresa, args.limite, args.modelo))
