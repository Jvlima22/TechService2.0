# Fase 2: inteligência artificial

Branch `claude/fase2-ia`, criada a partir de `claude/fase0-1-seguranca-infra`. Depende das fases 0 e 1.

## O que entrou

| Recurso | Onde aparece | O que a IA recebe | O que fica gravado |
|---|---|---|---|
| Sugestão de diagnóstico e orçamento | Botão **Sugerir com IA** no orçamento da OS (status diagnóstico ou recusada) | Item, campos do template, defeito, até 3 fotos da OS, rascunho atual e histórico de preços aprovados da empresa | Nada na OS até o técnico salvar. A sugestão fica em `ai_suggestions` para avaliar a qualidade depois |
| Preencher a OS por foto ou texto | Faixa **Preencher com IA** no formulário de nova OS | Foto da etiqueta/placa/nota e o texto do campo Problema | Nada: só preenche campos vazios do formulário |
| Explicação para leigo | Bloco **Entenda o orçamento** na página pública de aprovação | Item, defeito, diagnóstico e itens do orçamento | Texto e grupo do teste A/B em `orders.ai_explanation` |

Nome, telefone, e-mail e documento do cliente **nunca** vão para a IA.

### Regras que protegem o orçamento
- **Preço só vem do histórico.** O preço sugerido precisa ser exatamente o preço mediano de um item já aprovado pela empresa. Qualquer outro preço é zerado, e a linha fica destacada para o técnico preencher. A IA nunca estima preço de mercado.
- Ao salvar com itens sem preço, o sistema pede confirmação.
- O técnico pode desfazer a sugestão e voltar ao rascunho anterior.

### Teste A/B da explicação
Cada OS cai num grupo fixo pelo seu id: metade mostra a explicação, metade não. Em **Configurações > Integrações > Inteligência artificial** aparece a taxa de aprovação de cada grupo. A diferença só merece confiança com pelo menos 30 respostas em cada grupo. Se a explicação não ajudar, desligue no mesmo lugar.

## Cota e custo

| Plano | Ações de IA por mês |
|---|---|
| Starter | 100 |
| Pro | 1.000 |
| Enterprise | 5.000 |

- Cada sugestão, leitura de foto ou explicação gerada conta 1 ação.
- Chamadas que falham, são recusadas pela IA ou vêm incompletas não contam.
- A explicação é gerada uma vez por versão do orçamento; visitas seguintes à página usam o texto guardado.
- Consumo e tokens por empresa e mês ficam na coleção `ai_usage`.

Com o Claude Haiku 5.5 (US$ 0,10 por milhão de tokens de entrada e US$ 0,50 de saída), a ação mais cara, a sugestão com fotos, deve ficar perto de US$ 0,002. Uma oficina Starter que use as 100 ações custa menos de US$ 0,20 por mês. Confira o valor real com `avaliar_ia.py`, que imprime os tokens gastos.

## Para colocar no ar

1. **Chave da API:** crie uma conta no Console da Anthropic e uma chave de API. Cadastre-a na Vercel como `ANTHROPIC_API_KEY`, primeiro **só no ambiente Preview**.
2. **Limite de gasto:** defina um limite mensal no Console da Anthropic. É a proteção final contra uso inesperado.
3. **Tempo da função:** o `vercel.json` agora pede até 60 segundos para a API, porque uma sugestão com fotos leva de 5 a 20 segundos. Confira se o seu plano da Vercel aceita esse limite.
4. **Avalie antes de liberar:** rode a avaliação com umas 30 OS reais já entregues:
   ```
   python backend/scripts/avaliar_ia.py --empresa <company_id> --limite 30
   python backend/scripts/avaliar_ia.py --empresa <company_id> --limite 30 --modelo claude-sonnet-5-5
   ```
   O script só lê o banco e não consome a cota. Compare os dois modelos. Se o Haiku acertar bem menos itens que o Sonnet, troque `AI_MODEL`; o Sonnet 5.5 custa 20 vezes mais e ainda cabe no plano.
5. **Política de privacidade:** inclua a Anthropic como suboperadora dos dados das OS (item, defeito, fotos e diagnóstico).

## Também nesta branch
O `frontend/public/index.html` ainda carregava um script do Emergent e um PostHog que mandava eventos de uso de todas as páginas, inclusive a de aprovação do cliente, para `ap.emergent.sh`. Os dois foram removidos.
