import React,{useEffect,useState} from 'react';
import {Loader2, Plus, Search, ArrowUpRight, Inbox, Eye, EyeOff} from 'lucide-react';
import {Button} from './ui/button';
import {Dialog, DialogContent, DialogHeader, DialogTitle, DialogDescription} from './ui/dialog';
import {api,statuses, initials} from '../lib/api';
import {removeLightBackground} from '../lib/image';
import {useSession} from '../lib/session';

// The dialog primitives are implemented in JavaScript. Casting the wrappers here
// keeps the shared TypeScript components compatible with React 19 JSX children.
const TypedDialog = Dialog as any;
const TypedDialogContent = DialogContent as any;
const TypedDialogHeader = DialogHeader as any;
const TypedDialogTitle = DialogTitle as any;
const TypedDialogDescription = DialogDescription as any;

export const Btn = ({children, testId, secondary = false, small = false, ...props}: any) => (
  <Button data-testid={testId} className={`btn ${secondary ? 'btn-secondary' : 'btn-primary'} ${small ? 'btn-small' : ''}`} {...props}>
    {children}
  </Button>
);

export const IconBtn = ({children, testId, label, ...props}: any) => (
  <button className="icon-btn" data-testid={testId} aria-label={label} title={label} {...props}>
    {children}
  </button>
);

export const Badge = ({status, id}: any) => (
  <span data-testid={`status-${id}`} className={`status-badge status-${status} ${status === 'awaiting' ? 'blink' : ''}`}>
    <i />
    {statuses[status] || status}
  </span>
);

export const Avatar = ({name, size = '', id}: any) => (
  <span data-testid={id || `avatar-${name}`} className={`avatar ${size}`}>
    {initials(name)}
  </span>
);

// Uma única busca da foto por versão, compartilhada por todos os avatares da tela
// (barra lateral, topo e menu). A versão vem de session.user.profile_image_url, que muda
// a cada envio; assim, depois do upload, todos os avatares trocam juntos.
// O mesmo vale para o logo da empresa. A imagem exige o token, por isso vem como blob.
const imageCache: Record<string,{key:string; url:Promise<string>}> = {};
const loadImage = (endpoint:string, key:string) => {
  const current = imageCache[endpoint];
  if (current?.key === key) return current.url;
  const url = api.get(endpoint,{responseType:'blob'}).then(r=>URL.createObjectURL(r.data)).catch(()=>'');
  imageCache[endpoint] = {key, url};
  url.then(()=>current?.url.then(old=>{ if (old) URL.revokeObjectURL(old); }));
  return url;
};
const useProtectedImage = (endpoint:string, key:string) => {
  const [src,setSrc]=useState('');
  useEffect(()=>{
    if (!key) { setSrc(''); return; }
    let active = true;
    loadImage(endpoint, key).then(url=>{ if (active) setSrc(url); });
    return ()=>{ active = false; };
  },[endpoint,key]);
  return src;
};

// Uma conversão por imagem, compartilhada entre as telas que mostram o logo.
const cleanLogos: Record<string,Promise<string>> = {};
const useLogoWithoutBackground = (raw:string) => {
  const [src,setSrc]=useState('');
  useEffect(()=>{
    if (!raw) { setSrc(''); return; }
    let active = true;
    cleanLogos[raw] = cleanLogos[raw] || removeLightBackground(raw).catch(()=>raw);
    cleanLogos[raw].then(url=>{ if (active) setSrc(url); });
    return ()=>{ active = false; };
  },[raw]);
  return src;
};

// Logo da empresa na barra lateral, sem moldura e sem o fundo branco do arquivo;
// sem logo enviado, mostra as iniciais do nome.
export const CompanyLogo = ({className = 'company-avatar'}: any) => {
  const {session} = useSession();
  const company = session?.company || {};
  const raw = useProtectedImage('/company/logo', company.logo_url ? `${company.id}:${company.logo_url}` : '');
  const src = useLogoWithoutBackground(raw);
  return src
    ? <img src={src} className={`${className} has-logo`} alt={`Logo de ${company.name}`} data-testid="company-logo"/>
    : <span className={`${className} company-initials`} data-testid="company-logo-initials">{initials(company.name)}</span>;
};

export const UserAvatar = ({name, size = '', id}: any) => {
  const {session} = useSession();
  const imageUrl = session?.user?.profile_image_url || '';
  const src = useProtectedImage('/profile/avatar', imageUrl ? `${session.user.id}:${imageUrl}` : '');
  return <span data-testid={id || `user-avatar-${name}`} className={`avatar ${size}`}>{src?<img src={src} alt={`Foto de ${name}`}/>:initials(name)}</span>;
};

export const Loading = () => (
  <div className="loading" data-testid="loading-state">
    <Loader2 className="spin" />
    <span>Carregando seu workspace...</span>
  </div>
);

export const Empty = ({text = 'Nenhum registro encontrado', action}: any) => (
  <div className="empty" data-testid="empty-state">
    <Inbox size={30} />
    <p>{text}</p>
    {action}
  </div>
);

export const PageHead = ({eyebrow, title, description, children}: any) => (
  <div className="page-head">
    <div>
      <div className="eyebrow" data-testid="page-eyebrow">{eyebrow || 'ESPAÇO DE TRABALHO'}</div>
      <h1 data-testid="page-title">{title}</h1>
      {description && <p data-testid="page-description">{description}</p>}
    </div>
    <div className="page-actions">{children}</div>
  </div>
);

export const SearchBox = ({value, onChange, placeholder = 'Buscar...', id = 'search'}: any) => (
  <div className="search-box">
    <Search size={17} />
    <input data-testid={id} value={value} onChange={(e: any) => onChange(e.target.value)} placeholder={placeholder} />
  </div>
);

export const Modal = ({open, onClose, title, children, id = 'form-modal', description, className = ''}: any) => (
  <TypedDialog open={open} onOpenChange={(value: boolean) => !value && onClose()}>
    <TypedDialogContent data-testid={id} className={`app-modal ${className}`.trim()}>
      <TypedDialogHeader className="">
        <TypedDialogTitle data-testid={`${id}-title`}>{title}</TypedDialogTitle>
        <TypedDialogDescription
          data-testid={`${id}-description`}
          className={description ? '' : 'sr-only'}
        >
          {description || title}
        </TypedDialogDescription>
      </TypedDialogHeader>
      {children}
    </TypedDialogContent>
  </TypedDialog>
);

// Campo de senha com botão de olho para mostrar ou esconder o que foi digitado.
const PasswordInput = ({id, ...props}: any) => {
  const [visible, setVisible] = useState(false);
  return (
    <span className="password-input">
      <input id={id} data-testid={id} {...props} type={visible ? 'text' : 'password'} />
      <button
        type="button"
        className="password-toggle"
        data-testid={`${id}-toggle`}
        aria-label={visible ? 'Esconder senha' : 'Mostrar senha'}
        aria-pressed={visible}
        aria-controls={id}
        title={visible ? 'Esconder senha' : 'Mostrar senha'}
        onClick={e => { e.preventDefault(); setVisible(v => !v); }}
      >
        {visible ? <EyeOff size={16} /> : <Eye size={16} />}
      </button>
    </span>
  );
};

// Todo campo type="password" ganha o olho. Use noReveal para não mostrar o
// botão (ex.: "Confirmar senha").
export const Field = ({label, id, children, noReveal, ...props}: any) => (
  <label className="field" htmlFor={id}>
    <span data-testid={`${id}-label`}>{label}</span>
    {children || (props.type === 'password' && !noReveal
      ? <PasswordInput id={id} {...props} />
      : <input id={id} data-testid={id} {...props} />)}
  </label>
);

export const Select = ({id, children, ...props}: any) => (
  <select id={id} data-testid={id} {...props}>{children}</select>
);

export const Stat = ({label, value, icon: Icon, tone = 'blue', detail, id}: any) => (
  <div className={`stat-card ${tone}`} data-testid={`stat-${id}`}>
    <div className="stat-top">
      <span>{label}</span>
      <span className="stat-icon"><Icon size={18} /></span>
    </div>
    <strong data-testid={`stat-${id}-value`}>{value}</strong>
    <div className="stat-bottom">
      <span className="stat-indicator" />
      <span>{detail}</span>
      <ArrowUpRight size={14} />
    </div>
  </div>
);

export {Plus};
