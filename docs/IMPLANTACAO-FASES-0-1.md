# Implantação das Fases 0 e 1

Este documento lista o que muda no sistema e o que precisa ser configurado fora do código antes de publicar.
Faça na ordem: alguns itens deixam de funcionar se a variável não existir.

## O que mudou

### Fase 0: segurança dos pagamentos
- **Webhook do Asaas** (`/api/webhooks/asaas`): o corpo do webhook não é mais confiável. O sistema consulta a cobrança
  na API do Asaas com a chave da empresa e só registra o pagamento se o Asaas confirmar, com o valor informado pelo Asaas.
  Cada pagamento é registrado uma vez (webhook repetido não duplica). A OS passa de "Aguardando pagamento" para "Paga".
- **Pagamento online por empresa**: a cobrança é criada na conta Asaas da própria oficina (Configurações > Recebimentos),
  não mais numa chave global da plataforma. O ambiente (sandbox ou produção) vem do prefixo da chave.
  Sem Asaas configurado, a página de aprovação não mostra "Pagar online".
- **Webhook da Cakto** (`/api/payment/webhooks/cakto`): exige `CAKTO_WEBHOOK_SECRET` (assinatura HMAC no cabeçalho
  `X-Cakto-Signature` ou o campo `secret` do corpo). A ativação pelo e-mail do comprador
  só vale para um administrador ativo de uma única empresa.
- **Chaves fora do navegador**: o login e `/api/auth/me` não enviam mais `payment_settings` (chave do gateway e tokens OAuth)
  ao navegador, para nenhum perfil.
- **Limites de plano aplicados**: usuários (Starter 2, Pro 5) e campos personalizados (Starter 3; Pro e Enterprise ilimitados),
  conforme a página de Planos.

### Fase 1: saída do Emergent e preparação do domínio
- **Fotos no próprio MongoDB** (GridFS): perfil, logo e anexos. Não depende de serviço externo de armazenamento.
- **Rotina agendada** (notificações e expiração de orçamentos) roda pela Vercel e, opcionalmente, pelo GitHub Actions.
- **Frontend com endereço relativo** (`/api`): funciona em qualquer domínio sem recompilar com outra URL.
- **`APP_URL` deixou de derrubar o envio de orçamento**: sem ela, o link usa o domínio da requisição.
- `.env.example` documenta todas as variáveis.

## Passo a passo

### 1. Armazenamento de fotos
Nada a configurar: as fotos ficam no MongoDB do projeto (GridFS).

### 2. Rotina agendada
1. Gere um segredo: `python -c "import secrets; print(secrets.token_urlsafe(32))"` e cadastre como `CRON_SECRET` na Vercel.
2. O `vercel.json` agenda uma execução diária (limite do plano Hobby). No plano Pro, pode trocar para `*/15 * * * *`.
3. Para rodar a cada 15 minutos no Hobby: no GitHub, em Settings > Secrets and variables > Actions, cadastre
   `TECHSERVICE_URL` e `CRON_SECRET`. O workflow `.github/workflows/rotina-notificacoes.yml` passa a chamar a rotina.
   O GitHub desativa workflows agendados em repositórios públicos após 60 dias sem atividade.

### 3. Cakto
1. No painel da Cakto, em Integrações > Webhooks, defina um segredo para o webhook que aponta para
   `https://SEU-DOMINIO/api/payment/webhooks/cakto`.
2. Cadastre o mesmo valor como `CAKTO_WEBHOOK_SECRET` na Vercel.
3. Dispare um evento de teste pelo painel e confira a resposta: 401 indica segredo errado ou ausente.

### 4. Asaas (cada oficina)
1. A oficina cadastra a chave Asaas em Configurações > Recebimentos (provedor "Asaas").
2. No painel do Asaas da oficina, cadastrar um webhook para `https://SEU-DOMINIO/api/webhooks/asaas` com os eventos
   `PAYMENT_CONFIRMED` e `PAYMENT_RECEIVED`.
3. No mesmo webhook, preencher o token de autenticação com o valor de `ASAAS_WEBHOOK_TOKEN` (variável da Vercel).
   Sem ele o webhook é recusado com 401. Além do token, o pagamento só é registrado se a API do Asaas confirmar.

### 5. Domínio próprio (quando comprar)
1. Adicione o domínio no projeto da Vercel e configure o DNS indicado.
2. Atualize `APP_URL` e `FRONTEND_URL`.
3. Atualize os endereços de retorno do Mercado Pago, da Stripe e dos webhooks da Cakto e do Asaas.
4. Verifique o domínio no Resend (SPF/DKIM) e troque `RESEND_FROM_EMAIL` para um endereço desse domínio.

## Testes

```bash
pip install -r requirements.txt -r requirements-dev.txt
python -m pytest
```
