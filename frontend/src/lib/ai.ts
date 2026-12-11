import {useCallback,useEffect,useState} from 'react';
import {api} from './api';

export type AIUsage={configured:boolean;month:string;limit:number;used:number;remaining:number;features:Record<string,number>;customer_explanation:boolean};

// Consumo de IA do mês. Quando a IA não está configurada no servidor, os botões de IA ficam ocultos.
export const useAIUsage=(enabled=true)=>{
 const [usage,setUsage]=useState<AIUsage|null>(null);
 const reload=useCallback(()=>api.get('/ai/usage').then(r=>setUsage(r.data)).catch(()=>setUsage(null)),[]);
 useEffect(()=>{if(enabled)reload();},[enabled,reload]);
 return {usage,reload};
};

export const usageText=(u:AIUsage|null)=>u?`${u.used} de ${u.limit} ações de IA usadas este mês`:'';
