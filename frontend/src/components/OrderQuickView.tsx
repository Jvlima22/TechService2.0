import React,{useState,useEffect,useCallback,useRef} from 'react';
import {useNavigate} from 'react-router-dom';
import {MoreHorizontal,ExternalLink,Copy,Link2,Wallet,XCircle,ClipboardList,User,Headphones,Phone,Mail,MessageCircle,ChevronRight,Loader2} from 'lucide-react';
import {api,date,money,errorText} from '../lib/api';
import {useSession} from '../lib/session';
import {useTexts} from '../lib/texts';
import {Modal,Badge,Btn,Field,Select} from './Common';
import {nextActions,canCancel,canManage,actionLabel,actionIcons} from './orderActions';
import {toast} from 'sonner';

// Resumo da OS em um modal: dados do serviço, do cliente e do atendimento, e o
// menu ⋯ com as ações de gerenciamento. Editar orçamento, anexos e Pix continua
// na página completa, para não manter duas telas de edição iguais.

const PRIORITY: Record<string,string> = {normal:'Normal',high:'Alta',urgent:'Urgente'};
const NOT_PAYABLE = ['cancelled','rejected','open','diagnosis','awaiting'];
const NOTIFICATION_STATE: Record<string,string> = {not_configured:'Não configurado',pending:'Na fila',retry:'Nova tentativa agendada',sending:'Enviando',accepted:'Aceito pelo provedor',delivered:'Entregue',failed:'Falha de envio',unknown:'Envio não confirmado'};

const whatsapp = (phone: string) => {
  const digits = (phone || '').replace(/\D/g, '');
  if (digits.length < 10) return '';
  return `https://wa.me/${digits.length <= 11 ? '55' + digits : digits}`;
};

const copy = (text: string, done: string) =>
  navigator.clipboard.writeText(text).then(() => toast.success(done)).catch(() => toast.error('Não foi possível copiar. Abra a página completa e copie o link.'));

const Info = ({label, children, testId}: any) => (
  <div className="oqv-info"><dt>{label}</dt><dd data-testid={testId}>{children || '—'}</dd></div>
);

// Texto longo aparece em até 3 linhas; "Ver mais" abre o resto ali mesmo,
// para o modal não crescer além da tela com uma descrição grande.
const LongText = ({label, text, testId}: {label: string; text: string; testId?: string}) => {
  const ref = useRef<HTMLElement>(null);
  const [open, setOpen] = useState(false);
  const [long, setLong] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const check = () => setLong(el.scrollHeight > el.clientHeight + 1);
    check();
    const watch = new ResizeObserver(check);
    watch.observe(el);
    return () => watch.disconnect();
  }, [text]);
  return <div className="oqv-text">
    <dt>{label}</dt>
    <dd ref={ref as any} data-testid={testId} className={open ? '' : 'clamped'}>{text || '—'}</dd>
    {(long || open) && <button type="button" className="oqv-more" onClick={() => setOpen(!open)}>{open ? 'Ver menos' : 'Ver mais'}</button>}
  </div>;
};

export function OrderQuickView({orderId, onClose, onChanged}: {orderId: string|null; onClose: () => void; onChanged?: () => void}) {
  const {session} = useSession();
  const t = useTexts();
  const navigate = useNavigate();
  const role = session.user.role;
  const isAdmin = role === 'admin';
  const [data, setData] = useState<any>(null);
  const [failure, setFailure] = useState('');
  const [menu, setMenu] = useState(false);
  const [mode, setMode] = useState<'view'|'cancel'|'payment'>('view');
  const [busy, setBusy] = useState(false);
  const [reason, setReason] = useState('');
  const [link, setLink] = useState('');
  const menuRef = useRef<HTMLDivElement>(null);

  const load = useCallback(() => {
    if (!orderId) return Promise.resolve();
    return api.get(`/orders/${orderId}`).then(r => { setData(r.data); setFailure(''); }).catch(e => setFailure(errorText(e)));
  }, [orderId]);

  useEffect(() => { setData(null); setFailure(''); setMenu(false); setMode('view'); setReason(''); setLink(''); load(); }, [load]);

  useEffect(() => {
    if (!menu) return;
    const close = (e: any) => { if (!menuRef.current?.contains(e.target)) setMenu(false); };
    document.addEventListener('pointerdown', close);
    return () => document.removeEventListener('pointerdown', close);
  }, [menu]);

  const refresh = async () => { await load(); onChanged?.(); };
  const run = async (action: () => Promise<any>) => {
    setBusy(true); setMenu(false);
    try { await action(); } catch (e) { toast.error(errorText(e)); } finally { setBusy(false); }
  };
  const change = (status: string) => run(async () => {
    const r = await api.post(`/orders/${orderId}/status`, {status, reason: status === 'cancelled' ? reason : ''});
    if (r.data.approval_url) setLink(r.data.approval_url);
    toast.success('Status atualizado');
    setMode('view'); setReason('');
    await refresh();
  });
  const createLink = () => run(async () => {
    const r = await api.post(`/orders/${orderId}/approval-link`);
    setLink(r.data.approval_url);
    await copy(r.data.approval_url, 'Link de aprovação gerado e copiado');
    await refresh();
  });
  const pay = (e: any) => {
    e.preventDefault();
    const fd = new FormData(e.currentTarget);
    run(async () => {
      await api.post(`/orders/${orderId}/payment`, {amount: Number(fd.get('amount')), method: fd.get('method')});
      toast.success('Pagamento registrado');
      setMode('view');
      await refresh();
    });
  };
  const openPage = () => { onClose(); navigate(`/orders/${orderId}`); };

  const o = data?.order;
  const client = data?.client || {};
  const approvalLink = o ? (link || (o.status === 'awaiting' ? data.notifications.find((n: any) => n.link)?.link : '')) : '';
  const fields = o ? [...(session.template?.fields || []), ...(session.company?.custom_fields || [])].filter((f: any) => o.item_fields?.[f.id] || o.custom_values?.[f.id]) : [];
  const history = data ? [...data.history].sort((a: any, b: any) => String(b.created_at).localeCompare(String(a.created_at))) : [];
  const emails = data ? data.notifications.filter((n: any) => n.channel === 'email') : [];
  const paid = o?.paid || 0;
  const wa = whatsapp(client.phone);

  const actions = o && canManage(role) ? [
    ...nextActions(o, role).map(s => ({id: `transition-${s}`, label: actionLabel(s, o.status, t), icon: actionIcons[s] || ChevronRight, onClick: () => change(s)})),
    ...(['diagnosis','awaiting','rejected'].includes(o.status) && o.quote?.length > 0 ? [
      ...(approvalLink ? [{id: 'copy-link', label: 'Copiar link de aprovação', icon: Copy, onClick: () => { setMenu(false); copy(approvalLink, 'Link copiado'); }}] : []),
      {id: 'approval-link', label: approvalLink ? 'Renovar link de aprovação' : 'Gerar link de aprovação', icon: Link2, onClick: createLink},
    ] : []),
    ...(isAdmin && o.total > paid && !NOT_PAYABLE.includes(o.status) ? [{id: 'payment', label: 'Registrar pagamento', icon: Wallet, onClick: () => { setMenu(false); setMode('payment'); }}] : []),
    ...(canCancel(o) ? [{id: 'cancel', label: 'Cancelar OS', icon: XCircle, danger: true, onClick: () => { setMenu(false); setMode('cancel'); }}] : []),
  ] : [];

  return <Modal open={Boolean(orderId)} onClose={onClose} id="order-quick-view" className="order-quick-view"
    title={o ? `OS #${o.number}` : 'Ordem de serviço'} description={o?.item || ' '}>
    {o && canManage(role) && <div className="oqv-menu-wrap" ref={menuRef}>
      <button type="button" className={`oqv-menu-button${menu ? ' active' : ''}`} data-testid="quick-view-menu" aria-label={`Gerenciar OS ${o.number}`} aria-expanded={menu} onClick={() => setMenu(!menu)} disabled={busy}>
        {busy ? <Loader2 size={15} className="spin"/> : <MoreHorizontal size={16}/>}
      </button>
      {menu && <div className="folder-actions-menu oqv-actions" role="menu" data-testid="quick-view-actions">
        {actions.map(a => <button type="button" role="menuitem" key={a.id} data-testid={`quick-${a.id}`} className={`folder-action-item${(a as any).danger ? ' danger' : ''}`} onClick={a.onClick}><a.icon size={13}/>{a.label}</button>)}
        {actions.length > 0 && <hr/>}
        <button type="button" role="menuitem" data-testid="quick-open-page" className="folder-action-item" onClick={openPage}><ExternalLink size={13}/>Abrir página completa</button>
      </div>}
    </div>}

    {failure && <div className="error-alert" data-testid="quick-view-error">{failure}</div>}
    {!o && !failure && <div className="oqv-loading"><Loader2 size={20} className="spin"/></div>}

    {o && <div className="oqv-body">
      <div className="oqv-status">
        <Badge status={o.status} id="quick-view"/>
        <span className={`oqv-chip priority-${o.priority}`}>Prioridade {(PRIORITY[o.priority] || o.priority).toLowerCase()}</span>
        {o.due_date && <span className="oqv-chip">{t.due_label}: {date(o.due_date)}</span>}
      </div>

      {mode === 'cancel' && <form className="oqv-form" onSubmit={e => { e.preventDefault(); change('cancelled'); }}>
        <h3><XCircle size={14}/>Cancelar ordem de serviço</h3>
        <Field label="Motivo do cancelamento" id="quick-cancel-reason"><textarea id="quick-cancel-reason" data-testid="quick-cancel-reason" value={reason} onChange={e => setReason(e.target.value)} required minLength={3} autoFocus/></Field>
        <p className="muted">O cliente recebe um e-mail com esse motivo.</p>
        <div className="form-actions"><Btn secondary type="button" testId="quick-keep-order" onClick={() => setMode('view')}>Voltar</Btn><Btn testId="quick-confirm-cancel" type="submit" disabled={busy}>Confirmar cancelamento</Btn></div>
      </form>}

      {mode === 'payment' && <form className="oqv-form" onSubmit={pay}>
        <h3><Wallet size={14}/>Registrar pagamento</h3>
        <div className="form-grid">
          <Field label="Valor recebido (R$)" id="quick-payment-amount" name="amount" type="number" min="0.01" max={o.total - paid} step="0.01" defaultValue={(o.total - paid).toFixed(2)} required/>
          <Field label="Forma de pagamento" id="quick-payment-method"><Select id="quick-payment-method" name="method"><option value="pix">Pix</option><option value="cash">Dinheiro</option><option value="card">Cartão</option><option value="transfer">Transferência</option></Select></Field>
        </div>
        <div className="form-actions"><Btn secondary type="button" testId="quick-payment-back" onClick={() => setMode('view')}>Voltar</Btn><Btn testId="quick-payment-submit" type="submit" disabled={busy}>Confirmar pagamento</Btn></div>
      </form>}

      {mode === 'view' && <div className={`oqv-columns${o.quote?.length > 0 ? '' : ' no-budget'}`}>
        <section className="oqv-section oqv-service" data-testid="quick-service">
          <h3><ClipboardList size={14}/>Serviço</h3>
          <dl className="oqv-grid">
            <Info label="Entrada">{date(o.created_at, true)}</Info>
            <Info label={t.due_label}>{o.due_date ? date(o.due_date) : ''}</Info>
            {o.completed_at && <Info label="Concluído em">{date(o.completed_at, true)}</Info>}
            {fields.map((f: any) => <Info key={f.id} label={f.name}>{String(o.item_fields?.[f.id] || o.custom_values?.[f.id])}</Info>)}
          </dl>
          <LongText label={t.problem_label} text={o.problem} testId="quick-problem"/>
          {o.diagnosis && <LongText label="Diagnóstico" text={o.diagnosis} testId="quick-diagnosis"/>}
          {o.cancel_reason && <div className="error-alert" data-testid="quick-cancel-info">Cancelamento: {o.cancel_reason}</div>}
          {o.approval_decision && <div className="info-alert" data-testid="quick-approval-decision">{o.approval_decision.decision === 'approved' ? 'Aprovado' : 'Recusado'} por {o.approval_decision.name} em {date(o.approval_decision.at, true)}{o.approval_decision.reason && ` · ${o.approval_decision.reason}`}</div>}
        </section>

        {o.quote?.length > 0 && <section className="oqv-section oqv-budget" data-testid="quick-budget">
          <h3><Wallet size={14}/>Orçamento</h3>
          <div className="oqv-quote" data-testid="quick-quote">
            {o.quote.map((l: any, i: number) => <div className="oqv-quote-line" key={i}>
              <span>{l.description}{l.quantity !== 1 && <small>{l.quantity} × {money(l.unit_price)}</small>}</span>
              <strong>{money(l.quantity * l.unit_price)}</strong>
            </div>)}
            <div className="oqv-quote-total"><span>Total</span><strong data-testid="quick-total">{money(o.total)}</strong></div>
            {isAdmin && <>
              <div className="oqv-quote-sub"><span>Pago</span><span className="connected" data-testid="quick-paid">{money(paid)}</span></div>
              <div className="oqv-quote-sub"><span>Saldo pendente</span><span data-testid="quick-balance">{money(o.total - paid)}</span></div>
            </>}
          </div>
        </section>}

        <section className="oqv-section oqv-client" data-testid="quick-client">
          <h3><User size={14}/>Cliente</h3>
          <dl className="oqv-grid">
            <Info label="Nome" testId="quick-client-name">{client.name || o.client_name}</Info>
            <Info label="Documento">{client.document}</Info>
            <Info label="Telefone" testId="quick-client-phone">{client.phone && <span className="oqv-contact"><a href={`tel:${client.phone.replace(/[^\d+]/g, '')}`}><Phone size={12}/>{client.phone}</a>{wa && <a href={wa} target="_blank" rel="noreferrer" data-testid="quick-client-whatsapp"><MessageCircle size={12}/>WhatsApp</a>}</span>}</Info>
            <Info label="E-mail" testId="quick-client-email">{client.email && <a className="oqv-contact" href={`mailto:${client.email}`}><Mail size={12}/>{client.email}</a>}</Info>
          </dl>
          {client.notes && <LongText label="Observações" text={client.notes}/>}
        </section>

        <section className="oqv-section oqv-attendance" data-testid="quick-attendance">
          <h3><Headphones size={14}/>Atendimento</h3>
          <dl className="oqv-grid">
            <Info label="Responsável" testId="quick-technician">{o.technician_name}</Info>
            <Info label="Anexos">{data.attachments.length ? `${data.attachments.length} arquivo${data.attachments.length > 1 ? 's' : ''}` : 'Nenhum'}</Info>
            <Info label="E-mails ao cliente">{emails.length ? `${emails.length} · último: ${NOTIFICATION_STATE[emails[emails.length - 1].state] || emails[emails.length - 1].state}` : 'Nenhum'}</Info>
            {approvalLink && <Info label="Link de aprovação">válido até {date(o.approval_expires, true)}</Info>}
          </dl>
          {history.length > 0 && <div className="oqv-timeline" data-testid="quick-history">
            {history.slice(0, 4).map((h: any) => <div key={h.id}><strong>{h.description}</strong><span>{h.actor} · {date(h.created_at, true)}</span></div>)}
            {history.length > 4 && <button type="button" className="text-link" onClick={openPage}>Ver as {history.length} atividades na página completa<ChevronRight size={12}/></button>}
          </div>}
        </section>
      </div>}

      <div className="form-actions oqv-footer">
        <Btn secondary testId="quick-close" onClick={onClose}>Fechar</Btn>
        <Btn testId="quick-open-full" onClick={openPage}>Abrir página completa<ExternalLink size={14}/></Btn>
      </div>
    </div>}
  </Modal>;
}
