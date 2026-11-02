import { Link } from 'react-router-dom';

export function PageHeader({ eyebrow, title, description, actions }) {
  return <header className="page-header"><div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="actions">{actions}</div>}</header>;
}
export function Notice({ error, children, onRetry }) {
  if (!children && !error) return null;
  return <div className={`notice ${error ? 'notice-error' : ''}`} role={error ? 'alert' : 'status'}><span className="notice-message">{error || children}</span>{onRetry && <button type="button" onClick={onRetry}>重試</button>}</div>;
}
export function Loading({ text = '正在載入…' }) {
  return <div className="loading-state" role="status"><span className="spinner" />{text}</div>;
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
