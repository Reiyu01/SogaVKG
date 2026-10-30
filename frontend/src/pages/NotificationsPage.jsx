import { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { request, useResource } from '../api';
import { Empty, Loading, Notice, PageHeader } from '../ui';

const modules = { automation: '自動化 Flow', data_import: '資料導入', ingestion: '資料同步', mapping: '資料模型', query: 'AI 查詢', platform: '系統' };

export default function NotificationsPage() {
  const navigate = useNavigate();
  const [projectId, setProjectId] = useState('');
  const [sourceModule, setSourceModule] = useState('');
  const [unreadOnly, setUnreadOnly] = useState(false);
  const [error, setError] = useState('');
  const projects = useResource('/builder/projects');
  const query = new URLSearchParams({ limit: '200' });
  if (projectId) query.set('project_id', projectId);
  if (sourceModule) query.set('source_module', sourceModule);
  if (unreadOnly) query.set('unread_only', 'true');
  const resource = useResource(`/notifications?${query}`);
  const items = resource.data?.notifications || [];

  async function readAndOpen(item) {
    setError('');
    try {
      if (item.status !== 'read') await request(`/notifications/${encodeURIComponent(item.id)}/read`, { method: 'POST' });
      resource.reload();
      window.dispatchEvent(new Event('sogavkg-notifications-updated'));
      if (item.link) navigate(item.link);
      else if (item.project_id) navigate(`/projects/${encodeURIComponent(item.project_id)}/graph`);
    } catch (e) { setError(e.message); }
  }

  async function markAllRead() {
    setError('');
    try {
      const filters = new URLSearchParams();
      if (projectId) filters.set('project_id', projectId);
      if (sourceModule) filters.set('source_module', sourceModule);
      const suffix = filters.size ? `?${filters}` : '';
      await request(`/notifications/read-all${suffix}`, { method: 'POST' });
      resource.reload();
      window.dispatchEvent(new Event('sogavkg-notifications-updated'));
    } catch (e) { setError(e.message); }
  }

  return <main className="page notification-page">
    <PageHeader eyebrow="Notifications" title="通知" description="集中查看你有權限的專案與系統功能通知。" actions={<button onClick={markAllRead} disabled={!resource.data?.unread_count}>全部標示已讀</button>} />
    <Notice error={error || resource.error || projects.error} onRetry={projects.error ? projects.reload : resource.error ? resource.reload : undefined} />
    <section className="card notification-controls">
      <label>專案<select disabled={!!projects.error} value={projectId} onChange={(event) => setProjectId(event.target.value)}><option value="">所有可存取專案</option>{(projects.data?.projects || []).map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
      <label>來源<select value={sourceModule} onChange={(event) => setSourceModule(event.target.value)}><option value="">所有功能</option>{Object.entries(modules).map(([value, label]) => <option key={value} value={value}>{label}</option>)}</select></label>
      <label className="notification-unread-filter"><input type="checkbox" checked={unreadOnly} onChange={(event) => setUnreadOnly(event.target.checked)} />只看未讀</label>
      <span className="notification-total">未讀 {resource.data?.unread_count ?? '…'}</span>
    </section>
    {resource.loading || projects.loading ? <Loading text="載入通知…" /> : !resource.error && !projects.error && !items.length ? <Empty title={unreadOnly ? '沒有未讀通知' : '目前沒有通知'}>其他功能產生的通知會集中顯示在這裡。</Empty> : items.length ? <section className="notification-list" aria-label="通知清單">
      {items.map((item) => <article className={`notification-item ${item.status === 'unread' ? 'unread' : ''}`} key={item.id}>
        <button className="notification-item-open" onClick={() => readAndOpen(item)}>
          <span className="notification-item-icon" aria-hidden="true">{item.status === 'unread' ? '●' : '○'}</span>
          <span className="notification-item-main"><span className="notification-item-heading"><strong>{item.title}</strong><span className={`notification-severity ${item.severity || 'info'}`}>{item.severity === 'critical' ? '緊急' : item.severity === 'warning' ? '注意' : modules[item.source_module] || item.source_module}</span></span>
            <span className="notification-item-message">{item.message}</span>
            <span className="notification-item-meta">{item.project_name || '系統通知'}{item.source_entity ? ` · ${item.source_entity}${item.source_record_id ? ` #${item.source_record_id}` : ''}` : ''} · {item.created_at ? new Date(item.created_at).toLocaleString() : ''}</span>
          </span>
          <span className="notification-item-arrow" aria-hidden="true">›</span>
        </button>
      </article>)}
    </section> : null}
  </main>;
}
