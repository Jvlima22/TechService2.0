"""Modelos dos e-mails enviados pelo sistema.

Feitos em tabelas com CSS inline, o formato que Gmail, Outlook e Apple Mail
mostram do mesmo jeito. Todo texto vindo do usuário passa por escape().
"""
from datetime import datetime, timedelta, timezone
from html import escape
import os

from templates import TEMPLATES, status_label

BRASILIA = timezone(timedelta(hours=-3))

# Título e mensagem de cada status, do ponto de vista do cliente final.
STATUS_LABELS = {
    'open': ('OS aberta', 'Sua ordem de serviço foi registrada. Vamos avisar você a cada etapa.'),
    'diagnosis': ('Em análise', 'Nossa equipe está avaliando o serviço. Em breve você recebe o orçamento.'),
    'awaiting': ('Orçamento pronto', 'Seu orçamento está pronto. Confira os itens e aprove pelo botão abaixo.'),
    'approved': ('Orçamento aprovado', 'Obrigado! O serviço foi aprovado e seguirá para execução.'),
    'awaiting_payment': ('Aguardando pagamento', 'Para seguirmos com o serviço, conclua o pagamento.'),
    'paid': ('Pagamento confirmado', 'Recebemos o pagamento referente à sua ordem de serviço.'),
    'in_progress': ('Em execução', 'O serviço está sendo realizado pela nossa equipe.'),
    'completed': ('Serviço concluído', 'O serviço foi concluído. Qualquer dúvida, fale com a gente.'),
    'delivered': ('OS finalizada', 'Ordem de serviço finalizada. Obrigado pela confiança!'),
    'cancelled': ('OS cancelada', 'A ordem de serviço foi cancelada.'),
    'rejected': ('Orçamento recusado', 'O orçamento não foi aprovado. Se quiser rever algum item, fale com a gente.'),
}
# Status em que o cliente já tem um orçamento para ver.
WITH_QUOTE = {'awaiting', 'approved', 'awaiting_payment', 'paid', 'in_progress', 'completed', 'delivered', 'rejected'}

NAVY = '#071a3a'
BLUE = '#155eef'
INK = '#0f172a'
MUTED = '#64748b'
LINE = '#e6ebf2'
FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"


def money(value):
    # Espaço que não quebra: "R$" e o número ficam sempre na mesma linha.
    return f"R$\u00a0{float(value or 0):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')


def qty(value):
    v = float(value or 0)
    return str(int(v)) if v.is_integer() else f"{v:.2f}".replace('.', ',')


def base_url():
    return (os.environ.get('APP_URL') or os.environ.get('FRONTEND_URL') or '').rstrip('/')


def brand_logo_url():
    base = base_url()
    return f"{base}/branding/email-logo-white.png" if base else ''


def item_label(niche):
    t = next((t for t in TEMPLATES if t['id'] == niche), None)
    return (t or {}).get('item_label') or 'Serviço'


def br_datetime(value):
    try:
        dt = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
        if dt.tzinfo is None: dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(BRASILIA).strftime('%d/%m/%Y às %H:%M')
    except Exception:
        return ''


def button(link, label):
    link = escape(link, quote=True)
    return (f'<table role="presentation" cellspacing="0" cellpadding="0" border="0" align="center" style="margin:8px auto 4px;">'
            f'<tr><td bgcolor="{BLUE}" style="border-radius:10px;">'
            f'<a href="{link}" target="_blank" style="display:inline-block;padding:15px 30px;font-family:{FONT};font-size:16px;font-weight:700;'
            f'color:#ffffff;text-decoration:none;border-radius:10px;">{escape(label)}</a></td></tr></table>')


def header(company_name='', company_logo=''):
    """Logo da empresa (quadrado, em moldura branca) com o nome; sem logo, o da Tech Service."""
    if company_logo:
        logo = escape(company_logo, quote=True)
        inner = (f'<table role="presentation" cellspacing="0" cellpadding="0" border="0"><tr>'
                 f'<td style="padding-right:14px;"><img src="{logo}" width="48" height="48" alt="" '
                 f'style="display:block;width:48px;height:48px;border-radius:12px;border:0;"></td>'
                 f'<td style="font-family:{FONT};font-size:19px;font-weight:700;color:#ffffff;line-height:1.2;">{company_name}</td>'
                 f'</tr></table>')
    elif brand_logo_url():
        inner = (f'<img src="{escape(brand_logo_url(), quote=True)}" width="208" height="40" alt="Tech Service" '
                 f'style="display:block;width:208px;height:40px;border:0;">')
    else:
        inner = f'<div style="font-family:{FONT};font-size:22px;color:#ffffff;"><b>tech</b>service</div>'
    return f'<tr><td bgcolor="{NAVY}" style="padding:26px 32px;">{inner}</td></tr>'


def layout(preheader, head, body, footer):
    return f'''<!doctype html>
<html lang="pt-BR"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light"><meta name="supported-color-schemes" content="light">
<style>@media (max-width:620px){{.card{{width:100%!important;border-radius:0!important}}.pad{{padding-left:20px!important;padding-right:20px!important}}.h1{{font-size:23px!important}}}}</style>
</head>
<body style="margin:0;padding:0;background:#eef2f7;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:#eef2f7;font-size:1px;line-height:1px;">{escape(preheader)}&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;&#8199;&#847;</div>
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" bgcolor="#eef2f7"><tr><td align="center" style="padding:28px 10px;">
<table role="presentation" class="card" width="600" cellspacing="0" cellpadding="0" border="0" style="width:600px;max-width:600px;background:#ffffff;border-radius:16px;overflow:hidden;border:1px solid {LINE};">
{head}
<tr><td class="pad" style="padding:32px 32px 28px;font-family:{FONT};color:{INK};">{body}</td></tr>
<tr><td class="pad" style="padding:20px 32px;background:#f7f9fc;border-top:1px solid {LINE};font-family:{FONT};font-size:12px;line-height:1.6;color:{MUTED};text-align:center;">{footer}</td></tr>
</table>
<div style="font-family:{FONT};font-size:11px;color:#94a3b8;padding-top:14px;">Enviado com Tech Service</div>
</td></tr></table>
</body></html>'''


def row(label, value, strong=False, color=INK):
    weight = '700' if strong else '500'
    return (f'<tr><td style="padding:10px 0;border-bottom:1px solid {LINE};font-family:{FONT};font-size:14px;color:{MUTED};">{label}</td>'
            f'<td align="right" style="padding:10px 0;border-bottom:1px solid {LINE};font-family:{FONT};font-size:14px;font-weight:{weight};color:{color};">{value}</td></tr>')


def quote_table(order):
    lines = order.get('quote') or []
    if not lines: return ''
    out = []
    for l in lines:
        q, unit = float(l.get('quantity') or 0), float(l.get('unit_price') or 0)
        detail = f'<div style="font-size:12px;color:{MUTED};padding-top:3px;">{qty(q)} × {money(unit)}</div>' if q != 1 else ''
        out.append(f'<tr><td style="padding:12px 0;border-bottom:1px solid {LINE};font-family:{FONT};font-size:14px;color:{INK};">'
                   f'{escape(str(l.get("description", "")))}'
                   f'{detail}</td>'
                   f'<td align="right" valign="top" style="padding:12px 0;border-bottom:1px solid {LINE};font-family:{FONT};font-size:14px;font-weight:600;color:{INK};white-space:nowrap;">{money(q * unit)}</td></tr>')
    total, paid = float(order.get('total') or 0), float(order.get('paid') or 0)
    tail = [f'<tr><td style="padding:14px 0 4px;font-family:{FONT};font-size:15px;font-weight:700;color:{INK};">Total</td>'
            f'<td align="right" style="padding:14px 0 4px;font-family:{FONT};font-size:18px;font-weight:800;color:{INK};">{money(total)}</td></tr>']
    if paid > 0:
        tail.append(f'<tr><td style="padding:4px 0;font-family:{FONT};font-size:13px;color:{MUTED};">Pago</td>'
                    f'<td align="right" style="padding:4px 0;font-family:{FONT};font-size:13px;color:#15803d;font-weight:600;">{money(paid)}</td></tr>')
        tail.append(f'<tr><td style="padding:4px 0;font-family:{FONT};font-size:13px;color:{MUTED};">Saldo pendente</td>'
                    f'<td align="right" style="padding:4px 0;font-family:{FONT};font-size:13px;color:{BLUE};font-weight:700;">{money(total - paid)}</td></tr>')
    return (f'<div style="font-family:{FONT};font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:{MUTED};margin:26px 0 4px;">Orçamento</div>'
            f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0">{"".join(out)}{"".join(tail)}</table>')


def email_content(company, client, order, link='', custom_text=None, kind=None):
    niche = company.get('niche')
    company_name = escape(company.get('name') or 'Tech Service')
    client_name = escape((client.get('name') or 'Cliente').strip())
    number = escape(str(order.get('number', '')))
    status = order.get('status', '')
    title, message = STATUS_LABELS.get(status, ('Atualização da OS', 'Há uma nova atualização sobre sua ordem de serviço.'))
    if niche and status == 'diagnosis':
        title = status_label(niche, status)
    if kind == 'payment':
        title, message = 'Pagamento recebido', 'Obrigado! Registramos o seu pagamento.'
    item = escape(order.get('item') or '')
    problem = escape(order.get('problem') or '')
    diagnosis = escape(order.get('diagnosis') or '')
    label = escape(item_label(niche))

    parts = [
        f'<div style="font-size:12px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;color:{MUTED};">OS #{number}</div>',
        f'<h1 class="h1" style="margin:10px 0 8px;font-family:{FONT};font-size:26px;line-height:1.25;font-weight:800;color:{INK};">{escape(title)}</h1>',
        f'<p style="margin:0 0 22px;font-family:{FONT};font-size:16px;line-height:1.6;color:#475569;">Olá, {client_name}. {escape(message)}</p>',
    ]
    if custom_text:
        parts.append(f'<div style="margin:0 0 22px;padding:16px 18px;background:#f0f6ff;border-left:4px solid {BLUE};border-radius:8px;'
                     f'font-family:{FONT};font-size:15px;line-height:1.6;color:#1e293b;">{escape(custom_text)}</div>')
    if status == 'cancelled' and order.get('cancel_reason'):
        parts.append(f'<div style="margin:0 0 22px;padding:14px 18px;background:#fff5f5;border-left:4px solid #dc2626;border-radius:8px;'
                     f'font-family:{FONT};font-size:14px;line-height:1.6;color:#7f1d1d;"><b>Motivo:</b> {escape(order["cancel_reason"])}</div>')

    details = []
    if item: details.append(row(label, item, strong=True))
    if problem: details.append(row('Descrição', problem))
    if details:
        parts.append(f'<table role="presentation" width="100%" cellspacing="0" cellpadding="0" border="0" style="border-top:1px solid {LINE};">{"".join(details)}</table>')
    if status == 'awaiting' and diagnosis:
        parts.append(f'<div style="font-family:{FONT};font-size:12px;font-weight:700;letter-spacing:.06em;text-transform:uppercase;color:{MUTED};margin:26px 0 8px;">Avaliação</div>'
                     f'<p style="margin:0;font-family:{FONT};font-size:15px;line-height:1.6;color:#334155;">{diagnosis}</p>')
    if status in WITH_QUOTE:
        parts.append(quote_table(order))

    if link:
        cta = 'Ver e aprovar orçamento' if status == 'awaiting' else 'Ver ordem de serviço'
        parts.append(f'<div style="margin-top:30px;">{button(link, cta)}</div>')
        expires = br_datetime(order.get('approval_expires')) if status == 'awaiting' else ''
        if expires:
            parts.append(f'<p style="margin:12px 0 0;text-align:center;font-family:{FONT};font-size:12px;color:{MUTED};">Este link vale até {expires}.</p>')

    footer = (f'Você recebeu este e-mail porque tem uma ordem de serviço com <b style="color:{INK};">{company_name}</b>.<br>'
              f'Em caso de dúvidas, fale diretamente com a {company_name}.')
    logo = company.get('email_logo_url') or ''
    html = layout(f'{title} · OS #{order.get("number", "")} — {message}', header(company_name, logo), ''.join(parts), footer)

    total, paid = float(order.get('total') or 0), float(order.get('paid') or 0)
    text = [f"Olá, {client.get('name') or 'Cliente'}!", '', f"{title} — OS #{order.get('number', '')}", message]
    if custom_text: text += ['', custom_text]
    if status == 'cancelled' and order.get('cancel_reason'): text += [f"Motivo: {order['cancel_reason']}"]
    if order.get('item'): text += ['', f"{item_label(niche)}: {order['item']}"]
    if status in WITH_QUOTE and total:
        text += [f"Total: {money(total)}"] + ([f"Saldo pendente: {money(total - paid)}"] if paid else [])
    if link: text += ['', f"{'Ver e aprovar orçamento' if status == 'awaiting' else 'Ver ordem de serviço'}: {link}"]
    text += ['', company.get('name') or 'Tech Service']
    return html, '\n'.join(text), f'{title} · OS #{order.get("number", "")} · {company.get("name") or "Tech Service"}'


def password_reset_email(name, link):
    name = escape((name or '').strip())
    body = (f'<h1 class="h1" style="margin:0 0 10px;font-family:{FONT};font-size:26px;line-height:1.25;font-weight:800;color:{INK};">Redefinir sua senha</h1>'
            f'<p style="margin:0 0 24px;font-family:{FONT};font-size:16px;line-height:1.6;color:#475569;">Olá{', ' + name if name else ''}. Recebemos um pedido para redefinir a senha da sua conta. '
            f'Clique no botão abaixo para criar uma nova senha.</p>'
            f'{button(link, "Criar nova senha")}'
            f'<p style="margin:16px 0 0;text-align:center;font-family:{FONT};font-size:12px;color:{MUTED};">O link vale por 1 hora e só pode ser usado uma vez.</p>'
            f'<p style="margin:26px 0 0;font-family:{FONT};font-size:13px;line-height:1.6;color:{MUTED};">Se o botão não funcionar, copie e cole este endereço no navegador:<br>'
            f'<a href="{escape(link, quote=True)}" style="color:{BLUE};word-break:break-all;">{escape(link)}</a></p>')
    footer = 'Se você não pediu para redefinir a senha, ignore este e-mail. Sua senha continua a mesma.'
    html = layout('Use o link para criar uma nova senha. Ele vale por 1 hora.', header(), body, footer)
    text = (f"Olá!\n\nRecebemos um pedido para redefinir a senha da sua conta Tech Service.\n"
            f"Crie uma nova senha neste link (vale por 1 hora):\n{link}\n\nSe você não pediu, ignore este e-mail.")
    return html, text, 'Redefinir sua senha · Tech Service'
