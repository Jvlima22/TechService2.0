import React,{useState,useRef,useEffect} from 'react';
import {useNavigate} from 'react-router-dom';
import {Mic,Square,Send,X,Sparkles,Check,ArrowUpRight} from 'lucide-react';
import {api,errorText} from '../lib/api';
import {notifyDataChanged} from '../lib/dataEvents';
import {toast} from 'sonner';

type Action={token:string;kind:string;title:string;details:string[];danger:boolean;state:'pending'|'running'|'done'|'dismissed';link?:string};
type Msg={role:'user'|'assistant';content:string;actions?:Action[]};
type Session={r:any;text:string;done:boolean;warned:boolean;timer:number};

// Outros botões (ex.: o do topo no celular) abrem o painel por este evento.
const OPEN_ASSISTANT='tech-service:open-assistant';
export const openAssistant=()=>window.dispatchEvent(new Event(OPEN_ASSISTANT));

const Recognition:any=typeof window!=='undefined'?((window as any).SpeechRecognition||(window as any).webkitSpeechRecognition):null;
const EXAMPLES=['Cadastre a cliente Maria Souza, telefone 11 98888-7777','Abra uma OS para a Maria: notebook não liga, prioridade alta','Mude a OS 12 para em execução'];
const stateText:Record<string,string>={pending:'aguardando confirmação',running:'executando',done:'confirmada pelo usuário',dismissed:'descartada pelo usuário'};

// O assistente recebe o histórico em texto; as ações viram uma linha para ele saber o que foi confirmado.
const toHistory=(m:Msg)=>({role:m.role,content:(m.content+(m.actions?.length?'\n'+m.actions.map(a=>`[${a.title}: ${stateText[a.state]}]`).join('\n'):'')).slice(0,2000)});

export function VoiceAssistant(){
 const [open,setOpen]=useState(false);
 const [messages,setMessages]=useState<Msg[]>([]);
 const [input,setInput]=useState('');
 const [busy,setBusy]=useState(false);
 const [listening,setListening]=useState(false);
 const history=useRef<Msg[]>([]);history.current=messages;
 // Uma "sessão" por toque no microfone. Cada sessão cria um reconhecedor novo e é encerrada
 // por nós (resultado final, silêncio, toque em parar ou tempo esgotado), sem depender só do
 // onend do navegador: alguns (Safari no iPhone, Chrome no Android) às vezes não o disparam,
 // ou nunca marcam o resultado como final, e o microfone ficava preso em "ouvindo".
 const session=useRef<Session|null>(null);
 const sendRef=useRef<(t:string)=>void>(()=>{});
 const body=useRef<HTMLDivElement>(null);
 const navigate=useNavigate();

 useEffect(()=>{body.current?.scrollTo({top:body.current.scrollHeight,behavior:'smooth'});},[messages,busy]);
 useEffect(()=>()=>{if(session.current)finish(session.current,false);},[]);
 useEffect(()=>{const show=()=>setOpen(true);window.addEventListener(OPEN_ASSISTANT,show);return()=>window.removeEventListener(OPEN_ASSISTANT,show);},[]);

 const send=async(raw:string)=>{
  const text=raw.trim();if(!text||busy)return;
  const next=[...history.current,{role:'user' as const,content:text}];
  setMessages(next);setInput('');setBusy(true);
  let turns=next.slice(-12);while(turns.length&&turns[0].role!=='user')turns=turns.slice(1);
  try{
   const r=await api.post('/assistant/command',{messages:turns.map(toHistory)},{timeout:90000});
   setMessages(h=>[...h,{role:'assistant',content:r.data.reply,actions:(r.data.actions||[]).map((a:any)=>({...a,state:'pending'}))}]);
  }catch(e){setMessages(h=>[...h,{role:'assistant',content:errorText(e)}]);}
  finally{setBusy(false);}
 };

 const setAction=(token:string,patch:Partial<Action>)=>setMessages(h=>h.map(m=>m.actions?{...m,actions:m.actions.map(a=>a.token===token?{...a,...patch}:a)}:m));
 const confirm=async(a:Action)=>{
  setAction(a.token,{state:'running'});
  try{const r=await api.post('/assistant/execute',{token:a.token});setAction(a.token,{state:'done',link:r.data.link});toast.success(r.data.message);notifyDataChanged();}
  catch(e){setAction(a.token,{state:'pending'});toast.error(errorText(e));}
 };

 sendRef.current=send;

 // Encerra a sessão uma única vez: solta o reconhecedor, libera o botão e envia o que foi ouvido.
 const finish=(s:Session,deliver=true)=>{
  if(s.done)return;s.done=true;clearTimeout(s.timer);
  s.r.onresult=s.r.onerror=s.r.onend=null;
  try{s.r.abort();}catch{}
  if(session.current===s){session.current=null;setListening(false);}
  if(!deliver)return;
  const text=s.text.trim();
  if(text)sendRef.current(text);
  else if(!s.warned)toast.error('Não ouvi nada. Toque no microfone e fale de novo.');
 };
 const wait=(s:Session,ms:number)=>{clearTimeout(s.timer);s.timer=window.setTimeout(()=>finish(s),ms);};

 const listen=(retry=false)=>{
  const current=session.current;
  if(current){try{current.r.stop();}catch{}wait(current,1200);return;}
  if(!Recognition){toast.error('Seu navegador não reconhece voz. Use o Chrome ou digite o comando.');return;}
  const r=new Recognition();r.lang='pt-BR';r.interimResults=true;r.continuous=false;
  const s:Session={r,text:'',done:false,warned:false,timer:0};
  r.onresult=(e:any)=>{
   if(s.done)return;
   let t='';for(let i=0;i<e.results.length;i++)t+=e.results[i][0].transcript;
   s.text=t;setInput(t);
   // Resultado final: envia na hora. Sem final, envia o que ouviu após uma pausa.
   if(e.results[e.results.length-1].isFinal)finish(s);else wait(s,3000);
  };
  r.onerror=(e:any)=>{
   if(s.done)return;
   if(e.error==='not-allowed'||e.error==='service-not-allowed'){s.warned=true;toast.error('Permita o uso do microfone no navegador para falar com o assistente.');finish(s,false);return;}
   if(e.error!=='no-speech'&&e.error!=='aborted'&&!s.text.trim()){s.warned=true;toast.error('Não consegui ouvir. Tente de novo.');}
   finish(s);
  };
  r.onend=()=>finish(s);
  session.current=s;setListening(true);
  try{r.start();}
  catch{
   // Um reconhecedor anterior ainda não liberou o microfone: tenta de novo uma vez.
   s.warned=true;finish(s,false);
   if(!retry)window.setTimeout(()=>listen(true),400);else toast.error('Não consegui ligar o microfone. Tente de novo.');
   return;
  }
  wait(s,10000);  // nada ouvido em 10 s: encerra em vez de ficar preso em "ouvindo"
 };

 return <>
  {!open&&<button className="assistant-fab" data-testid="assistant-open" aria-label="Abrir assistente de voz" title="Assistente de voz" onClick={()=>setOpen(true)}><Mic size={22}/></button>}
  {open&&<section className="assistant-panel" data-testid="assistant-panel" aria-label="Assistente de voz">
   <header className="assistant-head">
    <span className="assistant-title"><Sparkles size={15}/>Assistente</span>
    <button className="icon-btn" aria-label="Fechar assistente" title="Fechar" onClick={()=>{if(session.current)finish(session.current,false);setOpen(false);}}><X size={16}/></button>
   </header>
   <div className="assistant-body" ref={body}>
    {!messages.length&&<div className="assistant-empty">
     <p>Fale ou digite o que precisa. Antes de qualquer alteração, você confirma na tela.</p>
     {EXAMPLES.map(x=><button key={x} className="assistant-example" onClick={()=>send(x)}>{x}</button>)}
    </div>}
    {messages.map((m,i)=><div key={i} className={`assistant-msg ${m.role}`}>
     <p>{m.content}</p>
     {m.actions?.map(a=><div key={a.token} className={`assistant-action${a.danger?' danger':''}${a.state!=='pending'&&a.state!=='running'?' settled':''}`} data-testid={`assistant-action-${a.kind}`}>
      <strong>{a.title}</strong>
      {a.details.map(d=><span key={d}>{d}</span>)}
      {(a.state==='pending'||a.state==='running')&&<div className="assistant-action-buttons">
       <button className="btn btn-secondary btn-small" disabled={a.state==='running'} onClick={()=>setAction(a.token,{state:'dismissed'})}>Cancelar</button>
       <button className={`btn btn-small ${a.danger?'assistant-danger-btn':'btn-primary'}`} data-testid="assistant-confirm" disabled={a.state==='running'} onClick={()=>confirm(a)}><Check size={13}/>{a.state==='running'?'Executando...':a.danger?'Confirmar exclusão':'Confirmar'}</button>
      </div>}
      {a.state==='done'&&<div className="assistant-action-result"><Check size={13}/>Feito{a.link&&<button onClick={()=>{navigate(a.link!);setOpen(false);}}>Abrir<ArrowUpRight size={12}/></button>}</div>}
      {a.state==='dismissed'&&<div className="assistant-action-result muted">Descartada</div>}
     </div>)}
    </div>)}
    {busy&&<div className="assistant-msg assistant"><p className="assistant-typing"><i/><i/><i/></p></div>}
   </div>
   <form className="assistant-input" onSubmit={e=>{e.preventDefault();send(input);}}>
    <button type="button" className={`assistant-mic${listening?' listening':''}`} data-testid="assistant-mic" onClick={()=>listen()} disabled={busy} aria-label={listening?'Parar de ouvir':'Falar comando'} title={listening?'Parar de ouvir':'Falar comando'}>{listening?<Square size={16}/>:<Mic size={18}/>}</button>
    <textarea value={input} rows={1} placeholder={listening?'Ouvindo...':'Fale ou digite um comando'} aria-label="Comando para o assistente" data-testid="assistant-input" onChange={e=>setInput(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'&&!e.shiftKey){e.preventDefault();send(input);}}}/>
    <button type="submit" className="assistant-send" disabled={busy||!input.trim()} aria-label="Enviar comando" title="Enviar"><Send size={16}/></button>
   </form>
  </section>}
 </>;
}
