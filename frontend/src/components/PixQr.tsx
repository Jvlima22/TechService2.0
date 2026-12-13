import React,{useEffect,useState} from 'react';
import QRCode from 'qrcode';

// QR Code do Pix gerado no navegador a partir do "copia e cola" que o servidor monta.
// Correção de erro "M" e margem de 2 módulos: o que os apps de banco leem sem esforço.
export const PixQr = ({code, size = 220}: {code: string; size?: number}) => {
  const [src, setSrc] = useState('');
  useEffect(() => {
    let active = true;
    QRCode.toDataURL(code, {errorCorrectionLevel: 'M', margin: 2, width: size * 2, color: {dark: '#0b1020', light: '#ffffff'}})
      .then((url: string) => { if (active) setSrc(url); })
      .catch(() => setSrc(''));
    return () => { active = false; };
  }, [code, size]);
  return <div className="pix-qr" style={{width: size, height: size}}>
    {src ? <img src={src} width={size} height={size} alt="QR Code do Pix" data-testid="pix-qr-image"/> : null}
  </div>;
};
