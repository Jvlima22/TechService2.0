import {useEffect,useRef} from 'react';

// Avisa as telas abertas que clientes/OS mudaram fora delas (ex.: pelo assistente de voz).
export const DATA_CHANGED='tech-service:data-changed';
export const notifyDataChanged=()=>window.dispatchEvent(new Event(DATA_CHANGED));
export function useDataChanged(fn:()=>void){
 const ref=useRef(fn);ref.current=fn;
 useEffect(()=>{const h=()=>ref.current();window.addEventListener(DATA_CHANGED,h);return()=>window.removeEventListener(DATA_CHANGED,h);},[]);
}
