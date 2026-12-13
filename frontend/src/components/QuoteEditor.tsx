import React,{useEffect,useState} from 'react';
import {Plus,Trash2,Save,ReceiptText,Sparkles,Undo2} from 'lucide-react';
import {api,money,errorText} from '../lib/api';
import {Link} from 'react-router-dom';
import {useAIUsage,usageText} from '../lib/ai';
import {Btn,Field,IconBtn} from './Common';
import {toast} from 'sonner';
import {useTexts} from '../lib/texts';

type Line={description:string;quantity:number;unit_price:number;price_source?:string};
const emptyLine=():Line=>({description:'',quantity:1,unit_price:0});
const confidenceLabel:Record<string,string>={baixa:'baixa',media:'média',alta:'alta'};

export const QuoteEditor=({order,onSaved}:any)=>{
 const t=useTexts();
 const editable=['diagnosis','rejected'].includes(order.status);
 const [diagnosis,setDiagnosis]=useState(order.diagnosis||'');
 const [lines,setLines]=useState<Line[]>(order.quote?.length?order.quote:[emptyLine()]);
 const [busy,setBusy]=useState(false);
 const [suggesting,setSuggesting]=useState(false);
 const [suggestion,setSuggestion]=useState<any>(null);
 const [previous,setPrevious]=useState<{diagnosis:string;lines:Line[]}|null>(null);
 const {usage,reload}=useAIUsage(editable);
 useEffect(()=>{setDiagnosis(order.diagnosis||'');setLines(order.quote?.length?order.quote:[emptyLine()]);setSuggestion(null);setPrevious(null);},[order.id,order.version,order.diagnosis,order.quote]);
 const [catalog,setCatalog]=useState<any[]>([]);
 useEffect(()=>{if(editable)api.get('/services').then(r=>setCatalog(r.data)).catch(()=>{});},[editable]);
 // Adiciona um serviço da tabela com o valor padrão; o valor continua editável na linha.
 const addFromCatalog=(id:string)=>{const s=catalog.find(c=>c.id===id);if(!s)return;const line:Line={description:s.name,quantity:1,unit_price:s.price};const empty=lines.findIndex(l=>!l.description&&!Number(l.unit_price));setLines(empty>=0?lines.map((l,j)=>j===empty?line:l):[...lines,line]);};
 const update=(i:number,k:string,v:any)=>setLines(lines.map((l,j)=>j===i?{...l,[k]:v,...(k==='unit_price'?{price_source:undefined}:{})}:l));
 const missingPrice=lines.filter(l=>l.price_source==='sem_referencia'&&!l.unit_price).length;

 const suggest=async()=>{
  setSuggesting(true);
  try{
   const r=await api.post(`/orders/${order.id}/ai/quote`);
   setPrevious({diagnosis,lines});
   setDiagnosis(r.data.diagnosis||diagnosis);
   if(r.data.lines.length)setLines(r.data.lines);
   setSuggestion(r.data);
   toast.success('Sugestão aplicada ao formulário. Revise antes de salvar.');
  }catch(e){toast.error(errorText(e));}
  finally{setSuggesting(false);reload();}
 };
 const undo=()=>{if(previous){setDiagnosis(previous.diagnosis);setLines(previous.lines);}setPrevious(null);setSuggestion(null);};

 const save=async(e:any)=>{
  e.preventDefault();
  if(missingPrice&&!window.confirm(`${missingPrice} item(ns) sugerido(s) pela IA estão sem preço. Salvar assim mesmo?`))return;
  setBusy(true);
  try{
   await api.put(`/orders/${order.id}/quote`,{diagnosis,quote:lines.map(({description,quantity,unit_price})=>({description,quantity,unit_price}))});
   toast.success('Orçamento salvo');onSaved();
  }catch(e){toast.error(errorText(e));}finally{setBusy(false);}
 };

 const title=<h2 data-testid="quote-section-title"><ReceiptText size={16}/>{t.diagnosis_title}</h2>;
 if(!editable)return <section className="detail-section">{title}<p data-testid="diagnosis-text">{order.diagnosis||t.diagnosis_empty}</p><div className="quote-preview mt">{order.quote?.map((l:any,i:number)=><div key={i} data-testid={`quote-preview-line-${i}`}><span>{l.description}<small style={{display:'block'}}>{l.quantity} × {money(l.unit_price)}</small></span><span>{money(l.quantity*l.unit_price)}</span></div>)}<div><strong>Total do orçamento</strong><strong data-testid="quote-preview-total">{money(order.total)}</strong></div></div></section>;

 // Sem IA configurada o cabeçalho fica exatamente como antes; com IA, ganha os botões ao lado do título.
 return <section className="detail-section">
  {usage?.configured?<div className="ai-heading">
   {title}
   <div className="ai-actions">
    {previous&&<Btn secondary small type="button" testId="ai-quote-undo" onClick={undo}><Undo2 size={13}/>Desfazer sugestão</Btn>}
    <Btn secondary small type="button" testId="ai-quote-suggest" disabled={suggesting||usage.remaining<=0} onClick={suggest} title={usageText(usage)}><Sparkles size={13}/>{suggesting?'Analisando a OS...':'Sugerir com IA'}</Btn>
   </div>
  </div>:title}
  {usage?.configured&&usage.remaining<=0&&<div className="info-alert ai-note" data-testid="ai-quota-exhausted">As ações de IA do seu plano neste mês acabaram. Faça upgrade em Planos para continuar usando.</div>}
  {suggestion&&<div className="ai-suggestion" data-testid="ai-quote-panel">
   <div className="ai-suggestion-head"><Sparkles size={14}/><strong>Rascunho da IA aplicado. Revise antes de salvar.</strong><span className={`ai-confidence ${suggestion.confidence}`}>Confiança {confidenceLabel[suggestion.confidence]}</span></div>
   {suggestion.checks?.length>0&&<><span className="ai-label">Testes para confirmar</span><ul>{suggestion.checks.map((c:string,i:number)=><li key={i}>{c}</li>)}</ul></>}
   {suggestion.missing_info?.length>0&&<><span className="ai-label">Informações que faltam</span><ul>{suggestion.missing_info.map((c:string,i:number)=><li key={i}>{c}</li>)}</ul></>}
   {missingPrice>0&&<p className="ai-warning" data-testid="ai-missing-price">Itens marcados não têm preço no histórico da empresa. Defina o valor antes de enviar.</p>}
   <small>{usageText(usage)}</small>
  </div>}
  <form onSubmit={save} className="form-stack">
   <Field label={t.diagnosis_label} id="quote-diagnosis"><textarea id="quote-diagnosis" data-testid="quote-diagnosis" value={diagnosis} onChange={e=>setDiagnosis(e.target.value)} required minLength={3} placeholder={t.diagnosis_placeholder}/></Field>
   <div className="quote-catalog" data-testid="quote-catalog">{catalog.length?<select aria-label="Adicionar serviço da tabela" data-testid="quote-catalog-select" value="" onChange={e=>addFromCatalog(e.target.value)}><option value="">+ Adicionar serviço da tabela</option>{catalog.map(c=><option key={c.id} value={c.id}>{c.name} · {money(c.price)}{c.unit?` / ${c.unit}`:''}</option>)}</select>:<span className="muted">Cadastre seus serviços em <Link to="/services">Serviços</Link> para montar orçamentos mais rápido.</span>}</div>
   {lines.map((l,i)=><div className={`quote-line${l.price_source==='sem_referencia'&&!l.unit_price?' needs-price':''}`} key={i}>
    <Field label={i===0?'Serviço / peça':undefined} id={`quote-description-${i}`} value={l.description} onChange={(e:any)=>update(i,'description',e.target.value)} placeholder="Descrição do serviço" required minLength={2}/>
    <Field label={i===0?'Qtd.':undefined} id={`quote-quantity-${i}`} type="number" min="0.01" step="0.01" value={l.quantity} onChange={(e:any)=>update(i,'quantity',Number(e.target.value))} required/>
    <Field label={i===0?'Valor unitário':undefined} id={`quote-price-${i}`} type="number" min="0" step="0.01" value={l.unit_price} onChange={(e:any)=>update(i,'unit_price',Number(e.target.value))} required/>
    <IconBtn testId={`remove-quote-line-${i}`} type="button" label="Remover item" disabled={lines.length===1} onClick={()=>setLines(lines.filter((_,j)=>j!==i))}><Trash2 size={14}/></IconBtn>
   </div>)}
   <div><Btn secondary small type="button" testId="add-quote-line" onClick={()=>setLines([...lines,emptyLine()])}><Plus size={13}/>Adicionar item</Btn></div>
   <div className="quote-total"><span>Total do orçamento</span><strong data-testid="quote-total">{money(lines.reduce((a,l)=>a+l.quantity*l.unit_price,0))}</strong></div>
   <Btn type="submit" testId="save-quote-button" disabled={busy}><Save size={15}/>{busy?'Salvando...':'Salvar orçamento'}</Btn>
  </form>
 </section>;
};
