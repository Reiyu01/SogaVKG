export function PageHeader({ eyebrow, title, description, actions }) {
  return <header className="page-header"><div>{eyebrow && <div className="eyebrow">{eyebrow}</div>}<h1>{title}</h1>{description && <p>{description}</p>}</div>{actions && <div className="actions">{actions}</div>}</header>;
}
export function Notice({ error, children, onRetry }) {
  if (!children && !error) return null;
  return <div className={`notice ${error ? 'notice-error' : ''}`} role={error ? 'alert' : 'status'}>{error || children}{onRetry && <button onClick={onRetry}>重新載入</button>}</div>;
}
export function Loading({ text = '正在載入…' }) {
  return <div className="loading-state" role="status"><span className="spinner" />{text}</div>;
}
export function Empty({ title, children, action }) {
  return <section className="empty-state"><span className="empty-symbol" aria-hidden="true">◇</span><h3>{title}</h3><p>{children}</p>{action}</section>;
}
export function Badge({ children, tone = '' }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}
