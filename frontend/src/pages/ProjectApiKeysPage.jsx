import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, PageHeader, ToastNotice } from '../ui';
import { request, useResource } from '../api';
import { apiUrl } from '../config';
import { confirmDialog } from '../feedback';

export default function ProjectApiKeysPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const projects = useResource('/builder/projects');
  const manageableProjects = (projects.data?.projects || []).filter((item) => item.can_manage_sharing || ['owner', 'manager'].includes(item.access_role));
  const requestedProjectId = searchParams.get('project_id');
  const project = manageableProjects.find((item) => item.id === requestedProjectId) || manageableProjects[0];
  const projectId = project?.id || '';
  const resource = useResource(projectId ? `/auth/projects/${encodeURIComponent(projectId)}/api-keys` : '/auth/me');
  const sourceProfiles = useResource(projectId ? `/builder/sources?project_id=${encodeURIComponent(projectId)}` : '/auth/me');
  const [name, setName] = useState('');
  const [expiresInDays, setExpiresInDays] = useState('90');
  const [scopes, setScopes] = useState(['query:ai']);
  const [revealedKey, setRevealedKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  useEffect(() => {
    if (!projects.loading && projectId !== requestedProjectId) setSearchParams(projectId ? { project_id: projectId } : {}, { replace: true });
  }, [projects.loading, projectId, requestedProjectId, setSearchParams]);
  useEffect(() => { setRevealedKey(''); }, [projectId]);

  async function createKey(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(''); setNotice(''); setRevealedKey('');
    try {
      const result = await request(`/auth/projects/${encodeURIComponent(projectId)}/api-keys`, {
        method: 'POST', body: JSON.stringify({ name: name.trim(), expires_in_days: Number(expiresInDays), scopes }),
      });
      setRevealedKey(result.api_key); setName(''); setScopes(['query:ai']); resource.reload();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function revoke(key) {
    if (!(await confirmDialog({ title: `撤銷「${key.name}」？`, message: '使用這把 Key 的外部系統會立即無法呼叫 API，撤銷後無法復原。', confirmLabel: '撤銷 Key', danger: true }))) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await request(`/auth/projects/${encodeURIComponent(projectId)}/api-keys/${encodeURIComponent(key.id)}`, { method: 'DELETE' });
      resource.reload(); setNotice('API Key 已撤銷。');
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function copyKey() {
    try { await navigator.clipboard.writeText(revealedKey); setNotice('已複製 API Key。請立即存入安全的憑證管理工具。'); }
    catch { setError('無法自動複製，請手動選取並複製上方 Key。'); }
  }

  const endpoint = new URL(apiUrl(`/api/v1/projects/${encodeURIComponent(projectId)}/query`), window.location.origin).toString();
  const autoBuildEndpoint = new URL(apiUrl(`/api/v1/projects/${encodeURIComponent(projectId)}/auto-build`), window.location.origin).toString();
  const savedSources = sourceProfiles.data?.sources || [];
  return <div className="page">
    <PageHeader title="外部系統 API" description="為外部系統建立專案限定的 API Key，並逐一授予所需權限。Key 只會在建立時顯示一次。" />
    <Notice error={error || projects.error || resource.error || sourceProfiles.error} onRetry={projects.error ? projects.reload : resource.error ? resource.reload : sourceProfiles.error ? sourceProfiles.reload : undefined} />
    <ToastNotice message={notice} />
    <section className="card" style={{ marginBottom: 20 }}>
      <label>選擇專案<select aria-label="選擇 API Key 專案" disabled={projects.loading || !projectId} value={projectId} onChange={(event) => { setRevealedKey(''); setNotice(''); setError(''); setSearchParams({ project_id: event.target.value }); }}>
        {projects.loading && <option value="">載入專案中…</option>}
        {!projects.loading && !projectId && <option value="">目前沒有可管理的專案</option>}
        {manageableProjects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
      </select></label>
      {project && <small className="muted" style={{ display: 'block', marginTop: 8 }}>Key 僅能存取「{project.name}」，不能跨專案使用。</small>}
    </section>
    {!projects.loading && !projectId ? <Empty title="沒有可管理的專案">只有專案擁有者、管理者或系統管理員可以建立與撤銷 API Key。</Empty> : <>
    <section className="card">
      <h2>建立 API Key</h2>
      <p className="muted">每把 Key 只對目前專案有效，每分鐘最多呼叫 30 次。只勾選此整合需要的權限。</p>
      <form onSubmit={createKey}>
        <div className="form-grid">
          <label>用途名稱<input required minLength={1} maxLength={100} value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：校務入口網站" /></label>
          <label>有效期限<select value={expiresInDays} onChange={(event) => setExpiresInDays(event.target.value)}><option value="30">30 天</option><option value="90">90 天</option><option value="180">180 天</option><option value="365">365 天</option></select></label>
        </div>
        <fieldset style={{ marginTop: 16, border: '1px solid var(--border, var(--border))', borderRadius: 10, padding: 14 }}>
          <legend>API 權限</legend>
          <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start', marginBottom: 10 }}><input type="checkbox" checked={scopes.includes('query:ai')} onChange={(event) => setScopes((current) => event.target.checked ? [...new Set([...current, 'query:ai'])] : current.filter((scope) => scope !== 'query:ai'))} /><span><strong>AI 查詢</strong><small style={{ display: 'block' }}>呼叫專案資料的自然語言查詢 API。</small></span></label>
          <label style={{ display: 'flex', gap: 8, alignItems: 'flex-start' }}><input type="checkbox" checked={scopes.includes('ingestion:write')} onChange={(event) => setScopes((current) => event.target.checked ? [...new Set([...current, 'ingestion:write'])] : current.filter((scope) => scope !== 'ingestion:write'))} /><span><strong>資料導入與自動建置</strong><small style={{ display: 'block' }}>允許建立來源設定、分析選取資料表並發布 Mapping。來源憑證會加密保存。</small></span></label>
        </fieldset>
        <div className="actions" style={{ marginTop: 16 }}><button className="primary" disabled={busy || !scopes.length}>{busy ? '處理中…' : '建立 API Key'}</button></div>
      </form>
      {revealedKey && <div className="notice" role="alert" style={{ marginTop: 16 }}>
        <strong>請現在複製並安全保存。離開此頁後將無法再次查看完整 Key。</strong>
        <code style={{ display: 'block', overflowWrap: 'anywhere', padding: 12, marginTop: 8, background: 'var(--surface)' }}>{revealedKey}</code>
        <button style={{ marginTop: 8 }} onClick={copyKey}>複製 Key</button>
        <p className="muted">呼叫端請將它存入環境變數或 Secret Manager，使用 `Authorization: Bearer &lt;API_KEY&gt;` 傳送。</p>
      </div>}
    </section>

    <section className="card" style={{ marginTop: 20 }}>
      <div className="row-between"><h2>API Keys</h2><Badge>{resource.data?.api_keys?.length || 0} 把</Badge></div>
      {resource.loading ? <Loading /> : resource.data?.api_keys?.length ? <div className="table-scroll"><table><thead><tr><th>用途</th><th>建立者</th><th>Key 前綴</th><th>權限</th><th>到期時間</th><th>上次使用</th><th>狀態</th><th>操作</th></tr></thead><tbody>
        {resource.data.api_keys.map((key) => <tr key={key.id}><td>{key.name}</td><td>{key.created_by_email || '帳號已停用或不存在'}</td><td><code>{key.token_prefix}…</code></td><td>{key.scopes.join(', ')}</td><td>{new Date(key.expires_at).toLocaleString()}</td><td>{key.last_used_at ? new Date(key.last_used_at).toLocaleString() : '尚未使用'}</td><td><Badge tone={key.revoked_at || new Date(key.expires_at) <= new Date() ? 'warning' : 'good'}>{key.revoked_at ? '已撤銷' : new Date(key.expires_at) <= new Date() ? '已過期' : '有效'}</Badge></td><td>{!key.revoked_at && new Date(key.expires_at) > new Date() && <button className="danger" disabled={busy} onClick={() => revoke(key)}>撤銷</button>}</td></tr>)}
      </tbody></table></div> : <Empty title="尚未建立 API Key">建立後，外部系統可依授權範圍呼叫此專案的 AI 查詢或自動建置 API。</Empty>}
    </section>

    <section className="card" style={{ marginTop: 20 }}>
      <h2>呼叫方式</h2>
      <p className="muted">使用 HTTPS 發送 POST。請勿把 Key 放在 URL、前端程式碼或日誌中。</p>
      <pre style={{ overflowX: 'auto', padding: 16, background: 'var(--surface-subtle)', borderRadius: 8 }}><code>{`curl -X POST '${endpoint}' \\\n  -H 'Authorization: Bearer $SOGAVKG_API_KEY' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"question":"有哪些尚未完成的維護工單？"}'`}</code></pre>
      <div className="row-between" style={{ marginTop: 24, alignItems: 'baseline' }}><h3 style={{ margin: 0 }}>資料導入與自動建置</h3><Link to="/guide/docs/auto-build-api">完整參數與重試教學 →</Link></div><p className="muted">以下網址已代入目前選取的專案（Project ID：<code>{projectId}</code>），呼叫時不必另外查找或手動填入 Project ID。呼叫 Auto-build 的 API Key 必須授予「資料導入與自動建置（ingestion:write）」權限。若缺少穩定主鍵或關係需要確認，API 會回傳建議且不發布 Mapping。資料庫密碼或 Google 憑證放在 HTTPS JSON body，後端會加密保存。</p><pre style={{ overflowX: 'auto', padding: 16, background: 'var(--surface-subtle)', borderRadius: 8 }}><code>{`curl -X POST '${autoBuildEndpoint}' \\\n  -H 'Authorization: Bearer $SOGAVKG_API_KEY' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"sources":[{"ref":"maintenance-db","name":"維護資料庫","source_type":"postgresql","config":{"host":"db.example.internal","port":5432,"database":"lab","username":"app_user","password":"由呼叫端安全載入"},"tables":["assets","maintenance_tickets"]}],"include_samples":false}'`}</code></pre>
        <h4>使用專案中已保存的來源</h4><p className="muted"><code>source_id</code> 是 SogaVKG 儲存的「資料來源設定 ID」，代表一組已保存的連線設定；不是 PostgreSQL 資料庫名稱、Google 試算表 ID，也不是 Project ID。使用它可以重用已保存的連線憑證，不必在每次自動建置請求重傳密碼或 Google 憑證。來源必須屬於目前專案且已啟用。</p>
        {sourceProfiles.loading ? <p className="muted">載入此專案的來源…</p> : savedSources.length > 0 ? <div className="table-scroll"><table><thead><tr><th>來源</th><th>類型</th><th>狀態</th><th>Source ID</th></tr></thead><tbody>{savedSources.map((source) => <tr key={source.id}><td>{source.name}</td><td>{({ postgresql: 'PostgreSQL', google_sheets: 'Google 試算表', sqlite: 'SQLite', uploaded_file: '上傳檔案' })[source.source_type] || source.source_type}</td><td>{source.active ? '已啟用' : '已停用'}</td><td><code style={{ overflowWrap: 'anywhere' }}>{source.id}</code></td></tr>)}</tbody></table></div> : <p className="muted">此專案目前沒有已保存的資料來源；可先用上方範例建立來源。</p>}
        <p className="muted">使用既有來源時，提供此處的 Source ID 和要建置的資料表名稱即可：</p><pre style={{ overflowX: 'auto', padding: 16, background: 'var(--surface-subtle)', borderRadius: 8 }}><code>{`curl -X POST '${autoBuildEndpoint}' \\\n  -H 'Authorization: Bearer $SOGAVKG_API_KEY' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"sources":[{"ref":"existing-source","source_id":"貼上上方 Source ID","tables":["資料表名稱"]}],"include_samples":false}'`}</code></pre>
        <p className="muted">第一次呼叫新來源設定時，不傳 <code>source_id</code>，改傳 <code>source_type</code> 和 <code>config</code>。回應的 <code>sources[].source_id</code> 可在修正主鍵或確認關係後重試時使用。</p>
    </section>
    </>}
  </div>;
}
