import {useEffect, useState} from 'react';
import {useNavigate, useParams} from 'react-router-dom';

// Links enviados ao cliente (orçamento, nova senha) trazem um código na URL.
// Ao abrir, o código vai para a memória desta aba (sessionStorage) e some da
// barra de endereço, do histórico e de capturas de tela. Recarregar a página
// continua funcionando enquanto a aba estiver aberta.
export function useLinkToken(storageKey: string, cleanPath: string): string {
  const {token} = useParams();
  const navigate = useNavigate();
  const [value] = useState(() => {
    if (token) { sessionStorage.setItem(storageKey, token); return token; }
    return sessionStorage.getItem(storageKey) || '';
  });
  useEffect(() => { if (token) navigate(cleanPath, {replace: true}); }, [token, cleanPath, navigate]);
  return value;
}

export const forgetLinkToken = (storageKey: string) => sessionStorage.removeItem(storageKey);
