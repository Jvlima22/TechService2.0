import React,{useState} from 'react';
import {Camera,Image,Download,Trash2,Loader2} from 'lucide-react';
import {api,errorText} from '../lib/api';
import {shrinkImage,MAX_UPLOAD} from '../lib/image';
import {Btn,IconBtn,Modal} from './Common';
import {toast} from 'sonner';
export const Attachments=({orderId,files,onSaved}:any)=>{
 const [busy,setBusy]=useState(''),[preview,setPreview]=useState<any>(null);
 // Várias fotos de uma vez: cada uma é reduzida e enviada separadamente, para
 // nenhuma requisição passar do limite de 4,5 MB da Vercel.
 const upload=async(e:any)=>{
  const list:File[]=Array.from(e.target.files||[]);e.target.value='';if(!list.length)return;
  let ok=0;const failed:string[]=[];
  for(let i=0;i<list.length;i++){
   setBusy(list.length>1?`Enviando ${i+1} de ${list.length}...`:'Enviando...');
   try{
    const small=await shrinkImage(list[i],1600);
    if(small.size>MAX_UPLOAD)throw new Error('A foto deve ter até 4 MB');
    const fd=new FormData();fd.append('file',small);
    await api.post(`/orders/${orderId}/attachments`,fd);ok++;
   }catch(err:any){
    const msg=err?.response?errorText(err):(err?.message||'Erro ao enviar');
    failed.push(`${list[i].name}: ${msg}`);
    if(err?.response?.status===507)break;
   }
  }
  setBusy('');
  if(ok)toast.success(ok===1?'Foto anexada':`${ok} fotos anexadas`);
  if(failed.length)toast.error(failed.length===1?failed[0]:`${failed.length} fotos não foram enviadas. ${failed[0]}`);
  if(ok)onSaved();
 };
 const open=async(f:any)=>{try{const r=await api.get(`/attachments/${f.id}`,{responseType:'blob'});setPreview({url:URL.createObjectURL(r.data),name:f.name});}catch(e){toast.error(errorText(e));}};
 const remove=async(id:string)=>{try{await api.delete(`/attachments/${id}`);toast.success('Foto removida');onSaved();}catch(e){toast.error(errorText(e));}};
 return <section className="detail-section"><h2 data-testid="attachments-title"><Camera size={16}/>Fotos e anexos <span className="count-pill">{files.length}</span></h2><div className="file-list">{files.map((f:any)=><div className="file-tile" key={f.id}><button data-testid={`view-attachment-${f.id}`} onClick={()=>open(f)} style={{display:'flex',alignItems:'center',gap:7}}><Image size={16}/><span>{f.name}</span></button><IconBtn testId={`delete-attachment-${f.id}`} label="Remover foto" onClick={()=>remove(f.id)}><Trash2 size={13}/></IconBtn></div>)}</div><div style={{marginTop:files.length?18:0}}><label className="file-upload-label" data-testid="photo-upload-label">{busy?<Loader2 size={15} className="spin"/>:<Camera size={15}/>}<span>{busy||'Anexar fotos'}</span><input data-testid="photo-upload-input" type="file" accept="image/png,image/jpeg,image/webp" multiple disabled={!!busy} onChange={upload}/></label></div><Modal open={!!preview} onClose={()=>{if(preview)URL.revokeObjectURL(preview.url);setPreview(null);}} title={preview?.name||'Foto'} id="attachment-preview">{preview&&<img data-testid="attachment-preview-image" src={preview.url} alt={preview.name} style={{width:'100%',maxHeight:'65vh',objectFit:'contain'}}/>}</Modal></section>
};