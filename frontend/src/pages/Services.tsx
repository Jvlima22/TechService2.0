import React,{useEffect,useState} from 'react';
import {Plus,Pencil,Trash2} from 'lucide-react';
import {api,errorText,money} from '../lib/api';
import {useSession} from '../lib/session';
import {PageHead,Btn,SearchBox,IconBtn,Empty,Loading,Modal,Field} from '../components/Common';
import {toast} from 'sonner';

export type Service = {id:string;name:string;price:number;unit?:string};

// Tabela de preços da empresa. O orçamento de cada OS puxa daqui o nome e o valor padrão,
// que continuam editáveis na OS. Só o administrador altera a tabela; a equipe consulta.
export default function Services(){
 const {session}=useSession();const isAdmin=session.user.role==='admin';
 const [services,setServices]=useState<Service[]>([]),[loaded,setLoaded]=useState(false),[search,setSearch]=useState('');
 const [editing,setEditing]=useState<Service|null>(null),[open,setOpen]=useState(false),[busy,setBusy]=useState(false);
 const load=()=>api.get('/services').then(r=>{setServices(r.data);setLoaded(true);}).catch(e=>toast.error(errorText(e)));
 useEffect(()=>{load();},[]);
 const filtered=services.filter(s=>s.name.toLowerCase().includes(search.toLowerCase()));
 const edit=(s:Service|null)=>{setEditing(s);setOpen(true);};
 const save=async(e:React.FormEvent<HTMLFormElement>)=>{
  e.preventDefault();const fd=new FormData(e.currentTarget);
  const body={name:String(fd.get('name')||'').trim(),price:Number(fd.get('price')),unit:String(fd.get('unit')||'').trim()};
  setBusy(true);
  try{
   if(editing)await api.put(`/services/${editing.id}`,body);else await api.post('/services',body);
   toast.success(editing?'Serviço atualizado':'Serviço adicionado à tabela');setOpen(false);load();
  }catch(err){toast.error(errorText(err));}finally{setBusy(false);}
 };
 const remove=async(s:Service)=>{
  if(!window.confirm(`Remover "${s.name}" da tabela? Orçamentos já feitos não mudam.`))return;
  try{await api.delete(`/services/${s.id}`);toast.success('Serviço removido');load();}catch(err){toast.error(errorText(err));}
 };
 return <>
  <PageHead title="Serviços" description="Sua tabela de preços. No orçamento de cada OS você escolhe o serviço e ajusta o valor se precisar.">
   {isAdmin&&<Btn testId="new-service-button" onClick={()=>edit(null)}><Plus size={16}/>Novo serviço</Btn>}
  </PageHead>
  <div className="filters-bar"><SearchBox id="services-search" value={search} onChange={setSearch} placeholder="Buscar serviço..."/></div>
  {!loaded?<Loading/>:!filtered.length?<Empty text={services.length?'Nenhum serviço encontrado.':'Nenhum serviço cadastrado ainda. Cadastre os serviços que você mais faz para montar orçamentos mais rápido.'}/>:
   <div className="panel"><table className="order-table services-table" data-testid="services-table">
    <thead><tr><th>SERVIÇO</th><th style={{width:'28%'}}>VALOR PADRÃO</th>{isAdmin&&<th style={{width:'96px'}}/>}</tr></thead>
    <tbody>{filtered.map(s=><tr key={s.id} data-testid={`service-row-${s.id}`} onClick={()=>isAdmin&&edit(s)}>
     <td><strong className="service-name">{s.name}</strong></td>
     <td>{money(s.price)}{s.unit?<small className="muted"> / {s.unit}</small>:null}</td>
     {isAdmin&&<td><div className="row-actions">
      <IconBtn testId={`edit-service-${s.id}`} label="Editar serviço" onClick={(e:any)=>{e.stopPropagation();edit(s);}}><Pencil size={14}/></IconBtn>
      <IconBtn testId={`remove-service-${s.id}`} label="Remover serviço" onClick={(e:any)=>{e.stopPropagation();remove(s);}}><Trash2 size={14}/></IconBtn>
     </div></td>}
    </tr>)}</tbody>
   </table></div>}
  <Modal open={open} onClose={()=>setOpen(false)} title={editing?'Editar serviço':'Novo serviço'} id="service-modal">
   <form key={editing?.id||'new'} onSubmit={save}><div className="form-grid">
    <div className="full"><Field id="service-name" name="name" label="Nome do serviço" placeholder="Ex.: Instalação de chuveiro" defaultValue={editing?.name||''} required minLength={2} maxLength={150}/></div>
    <Field id="service-price" name="price" label="Valor padrão (R$)" type="number" min="0" step="0.01" inputMode="decimal" defaultValue={editing?.price??''} required/>
    <Field id="service-unit" name="unit" label="Unidade (opcional)" placeholder="Ex.: un, m², hora" defaultValue={editing?.unit||''} maxLength={20}/>
   </div><div className="form-actions"><Btn secondary type="button" testId="service-cancel" onClick={()=>setOpen(false)}>Cancelar</Btn><Btn testId="service-submit" type="submit" disabled={busy}>{busy?'Salvando...':'Salvar'}</Btn></div></form>
  </Modal>
 </>;
}
