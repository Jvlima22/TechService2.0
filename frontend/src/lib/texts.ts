import {useSession} from './session';

// Textos que variam por nicho. Cada template do backend pode sobrescrever qualquer chave em
// template.texts; o que não vier usa o padrão abaixo (vocabulário de assistência técnica).
export const DEFAULT_TEXTS = {
  item_placeholder: 'Ex.: descreva o item ou serviço',
  problem_label: 'Problema relatado',
  problem_placeholder: 'Relato do cliente e condições de entrada',
  due_label: 'Previsão de entrega',
  diagnosis_title: 'Diagnóstico e orçamento',
  diagnosis_label: 'Diagnóstico técnico',
  diagnosis_placeholder: 'Descreva a avaliação técnica e o serviço necessário',
  diagnosis_empty: 'Diagnóstico ainda não registrado.',
  start_diagnosis: 'Iniciar diagnóstico',
  deliver_action: 'Registrar entrega',
  item_column: 'EQUIPAMENTO / SERVIÇO',
  entry_column: 'Entrada / Diagnóstico',
  column_labels: {} as Record<string,string>,
};
export type Texts = typeof DEFAULT_TEXTS;

export const useTexts = (): Texts => {
  const ctx = useSession();
  return {...DEFAULT_TEXTS, ...(ctx?.session?.template?.texts || {})};
};
