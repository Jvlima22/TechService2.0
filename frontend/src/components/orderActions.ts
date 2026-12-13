import {Play,Send,CheckCircle2,Truck,Wallet} from 'lucide-react';
import {statuses,transitions,Order} from '../lib/api';

// Ações de status usadas no menu dos cartões do kanban e no menu do modal da OS.
// Ficam num lugar só para as duas telas oferecerem sempre as mesmas opções.

// Pagamento e entrega são do administrador; o servidor recusa essas mudanças para técnico.
const ADMIN_ONLY = ['paid', 'delivered'];

export const canManage = (role: string) => role === 'admin' || role === 'technician';

export const nextActions = (order: Order, role: string) =>
  (transitions[order.status] || []).filter(s => s !== 'cancelled' && (role === 'admin' || !ADMIN_ONLY.includes(s)));

export const canCancel = (order: Order) => (transitions[order.status] || []).includes('cancelled');

export const actionLabel = (target: string, current: string, t: any) => ({
  diagnosis: current === 'open' ? t.start_diagnosis : 'Revisar orçamento',
  awaiting: 'Enviar para aprovação',
  awaiting_payment: 'Registrar aprovação do cliente',
  paid: 'Marcar como pago',
  in_progress: 'Iniciar execução',
  completed: 'Concluir serviço',
  delivered: t.deliver_action,
} as Record<string, string>)[target] || statuses[target];

export const actionIcons: Record<string, any> = {
  diagnosis: Play, awaiting: Send, awaiting_payment: CheckCircle2, paid: Wallet,
  in_progress: Play, completed: CheckCircle2, delivered: Truck,
};
