import {useEffect,useState} from 'react';

// Mesmo corte do CSS de celular (mobile.css): até 760px de largura.
export const MOBILE_QUERY = '(max-width: 760px)';
export const isMobileNow = () => typeof window !== 'undefined' && window.matchMedia(MOBILE_QUERY).matches;

export function useMobile() {
  const [mobile, setMobile] = useState(isMobileNow);
  useEffect(() => {
    const query = window.matchMedia(MOBILE_QUERY);
    const update = () => setMobile(query.matches);
    update();
    query.addEventListener('change', update);
    return () => query.removeEventListener('change', update);
  }, []);
  return mobile;
}
