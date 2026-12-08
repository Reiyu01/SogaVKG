import { useContext, useEffect, useId, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { WorkspaceContext } from './workspaceContext';
import { toast } from './feedback';

export function PageHeader({ eyebrow, title, description, actions }) {
  const inWorkspace = useContext(WorkspaceContext);
  if (inWorkspace) return <header className="page-header compact"><h1 className="visually-hidden">{title}</h1>{description && <p className="page-hint"><InfoIcon />{description}</p>}{actions && <div className="actions">{actions}</div>}</header>;
  return <header className="page-header"><div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="actions">{actions}</div>}</header>;
}
export function InfoIcon() {
  return <svg className="info-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><circle cx="10" cy="10" r="7.5" /><path d="M10 9v4.5M10 6.4v.1" strokeLinecap="round" /></svg>;
}
export function Notice({ error, children, onRetry }) {
  if (!children && !error) return null;
  return <div className={`notice ${error ? 'notice-error' : ''}`} role={error ? 'alert' : 'status'}><span className="notice-message">{error || children}</span>{onRetry && <button type="button" onClick={onRetry}>重試</button>}</div>;
}
export function Loading({ text = '正在載入…' }) {
  return <div className="loading-state skeleton-loading" role="status" aria-live="polite">
    <span className="loading-label"><span className="spinner" />{text}</span>
    <span className="skeleton-line" aria-hidden="true" /><span className="skeleton-line short" aria-hidden="true" /><span className="skeleton-line" aria-hidden="true" />
  </div>;
}
// Grey outline of a page while its code or data loads.
export function PageSkeleton({ variant = 'page' }) {
  if (variant === 'graph') return <div className="page-skeleton graph" role="status" aria-label="正在載入圖譜"><div className="skeleton-toolbar"><span className="skeleton-block w-30" /><span className="skeleton-block w-20" /></div><div className="skeleton-canvas" /></div>;
  return <div className="page page-skeleton" role="status" aria-label="正在載入頁面">
    <span className="skeleton-block w-40 tall" /><span className="skeleton-block w-60" />
    <div className="skeleton-grid">{[0, 1, 2].map((index) => <div className="skeleton-card" key={index}><span className="skeleton-block w-40" /><span className="skeleton-block w-80" /><span className="skeleton-block w-60" /></div>)}</div>
  </div>;
}
export function Empty({ title, children, action }) {
  return <section className="empty-state"><span className="empty-symbol" aria-hidden="true"><svg viewBox="0 0 40 40" fill="none"><path d="m20 5 13 7.2v15.6L20 35l-13-7.2V12.2L20 5Z" /><path d="m7 12.2 13 7.4 13-7.4M20 19.6V35" /><path d="M14.5 9 27.8 16.5" /></svg></span><h3>{title}</h3><p>{children}</p>{action}</section>;
}
export function Badge({ children, tone = '' }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

export function NotFoundPage() {
  return <main className="page not-found-page">
    <section className="not-found-content" aria-labelledby="not-found-title">
      <span className="not-found-code">404</span>
      <h1 id="not-found-title">找不到這個頁面</h1>
      <p>網址可能已變更，或你沒有可前往的頁面。</p>
      <Link className="button primary" to="/projects">返回專案列表</Link>
    </section>
  </main>;
}

// Overflow menu for secondary and destructive actions, so cards keep one clear primary action.
export function MoreMenu({ label, items }) {
  const [open, setOpen] = useState(false);
  const root = useRef(null);
  const trigger = useRef(null);
  const menuId = useId();
  useEffect(() => {
    if (!open) return undefined;
    const menuItems = () => [...(root.current?.querySelectorAll('[role="menuitem"]:not(:disabled)') || [])];
    menuItems()[0]?.focus();
    const close = (event) => { if (!root.current?.contains(event.target)) setOpen(false); };
    const keys = (event) => {
      if (event.key === 'Escape') { setOpen(false); trigger.current?.focus(); return; }
      if (event.key === 'Tab') { setOpen(false); return; }
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
      const list = menuItems();
      if (!list.length) return;
      event.preventDefault();
      const index = list.indexOf(document.activeElement);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? list.length - 1
        : event.key === 'ArrowDown' ? (index + 1) % list.length : (index - 1 + list.length) % list.length;
      list[next].focus();
    };
    document.addEventListener('pointerdown', close);
    document.addEventListener('keydown', keys);
    return () => { document.removeEventListener('pointerdown', close); document.removeEventListener('keydown', keys); };
  }, [open]);
  return <div className="more-menu" ref={root}>
    <button ref={trigger} type="button" className="icon-button" aria-label={label} aria-haspopup="menu" aria-expanded={open} aria-controls={open ? menuId : undefined} onClick={() => setOpen((value) => !value)}
      onKeyDown={(event) => { if (event.key === 'ArrowDown' && !open) { event.preventDefault(); event.stopPropagation(); setOpen(true); } }}><span aria-hidden="true">⋯</span></button>
    {open && <div className="more-menu-list" role="menu" id={menuId} aria-label={label}>{items.filter(Boolean).map((item) => <button key={item.label} type="button" role="menuitem" className={item.danger ? 'danger' : ''} disabled={item.disabled} onClick={() => { setOpen(false); trigger.current?.focus(); item.onSelect(); }}>{item.label}</button>)}</div>}
  </div>;
}

// Shows a success message as a corner toast whenever it changes, instead of an inline banner.
export function ToastNotice({ message, tone = 'success' }) {
  useEffect(() => { if (message) toast(message, tone); }, [message, tone]);
  return null;
}

// One search box style for the whole app: magnifier icon, filters as you type, clear button.
export function SearchField({ value, onChange, label, placeholder, className = '', onSubmit }) {
  return <div className={`search-field ${className}`} role="search">
    <svg className="search-field-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.7" aria-hidden="true"><circle cx="9" cy="9" r="5.5" /><path d="m13.2 13.2 3.3 3.3" strokeLinecap="round" /></svg>
    <input type="search" aria-label={label} placeholder={placeholder || label} value={value} maxLength={200} onChange={(event) => onChange(event.target.value)} onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); onSubmit?.(value); } if (event.key === 'Escape' && value) { event.preventDefault(); onChange(''); } }} />
    {value && <button type="button" className="search-field-clear" aria-label="清除搜尋" onClick={() => onChange('')}>×</button>}
  </div>;
}
