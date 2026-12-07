import { useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Badge, Empty, Loading, MoreMenu, Notice, PageHeader, ToastNotice } from '../ui';
import { invalidateProjectView, request, useProjectList, useResource, useUnsavedChanges } from '../api';
import { ProjectListPagination, ProjectListSearch } from './ProjectListPagination';
import { confirmDialog } from '../feedback';

const fields = {
  sqlite: [['path', '資料庫檔案路徑', 'text']],
  postgresql: [['host', 'Host', 'text'], ['port', 'Port', 'number'], ['database', 'Database', 'text'], ['username', 'Username', 'text'], ['credential_ref', '密碼環境變數名稱（選填）', 'text']],
  google_sheets: [['spreadsheet_id', '試算表 ID', 'text'], ['credential_ref', '服務帳戶憑證環境變數名稱（選填）', 'text']],
  http_json: [['base_url', 'HTTPS Base URL', 'url'], ['api_key_header', 'API Key 標頭名稱', 'text']],
};
export default function SourcesPage() {
  const { projectId } = useParams();
  const project = encodeURIComponent(projectId);
  const sources = useProjectList(`/builder/sources?project_id=${project}`, { timeoutMs: 20000 });
  const items = sources.data?.sources || [];
  const usageParams = new URLSearchParams();
  for (const source of items) usageParams.append('source_ids', source.id);
  const usage = useResource(items.length ? `/builder/projects/${project}/source-usage?${usageParams}` : null,
    { keepData: true, timeoutMs: 45000 });
  const [editing, setEditing] = useState(null);
  const [busy, setBusy] = useState('');
  const lock = useRef(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [checks, setChecks] = useState({});
  const original = items.find((item) => item.id === editing?.id);
  useUnsavedChanges(!!editing && !!original && (editing.name !== original.name || Object.entries(editing.config).some(([key, value]) => {
    if (['password', 'service_account_json', 'api_token', 'api_username', 'api_password'].includes(key)) return !!value;
    if (key === 'resources_json') return value !== JSON.stringify(original.config.resources || [], null, 2);
    return value !== original.config[key];
  })));
  const usedBy = (id) => usage.data?.bindings?.[id] || [];
  async function action(id, operation) {
    if (lock.current) return;
    lock.current = true; setBusy(id); setError(''); setNotice('');
    try { await operation(); } catch (e) { setError(e.message); } finally { lock.current = false; setBusy(''); }
  }
  const mutate = async (path, options, message) => {
    await request(path, options); sources.reload(); usage.reload(); invalidateProjectView(projectId); setNotice(message);
  };
  async function test(source) {
    const result = await request(`/builder/sources/${source.id}/schema?project_id=${projectId}`, { method: 'POST' });
    setChecks((current) => ({ ...current, [source.id]: `${new Date().toLocaleTimeString()} 檢查成功 · ${result.tables?.length ?? 0} 個資料表` }));
  }
  async function save(event) {
    event.preventDefault();
    await action(editing.id, async () => {
      const config = { ...editing.config };
      if (editing.source_type === 'postgresql') { config.port = Number(config.port || 5432); if (!config.password) delete config.password; }
      if (editing.source_type === 'http_json') {
        config.resources = JSON.parse(config.resources_json || '[]');
        delete config.resources_json;
        if (config.auth_type === 'bearer' && config.api_token) config.api_credential = { token: config.api_token };
        else if (config.auth_type === 'api_key' && config.api_token) config.api_credential = { api_key: config.api_token };
        else if (config.auth_type === 'basic' && config.api_username && config.api_password) config.api_credential = { username: config.api_username, password: config.api_password };
        else if (config.auth_type === 'basic' && (!!config.api_username !== !!config.api_password)) throw new Error('更換 Basic 憑證時，請同時輸入帳號和密碼；兩者都留白則沿用現有憑證。');
        delete config.api_token; delete config.api_username; delete config.api_password;
      }
      await mutate(`/builder/sources/${editing.id}`, { method: 'PUT', body: JSON.stringify({ project_id: projectId, name: editing.name.trim(), source_type: editing.source_type, config }) }, '已儲存來源設定；請檢查連線以確認可讀取。');
      setChecks((current) => ({ ...current, [editing.id]: '' })); setEditing(null);
    });
  }
  return <div className="page"><PageHeader title="資料來源" description="管理專案可用的資料來源。系統上傳檔保存在平台暫存區，外部來源則由平台唯讀連線。" actions={<Link className="button primary" to={`/projects/${projectId}/build?tab=configure`}>新增來源與模型</Link>} />
    <Notice error={error || sources.error || usage.error} onRetry={sources.error ? sources.reload : usage.error ? usage.reload : undefined} /><ToastNotice message={notice} />
    <ProjectListSearch list={sources} label="搜尋資料來源名稱" />
    {sources.loading && !sources.data ? <Loading /> : items.length ? <div className="card-grid">{items.map((source) => <article className="card source-profile-card" key={source.id}>
      <div className="row-between"><Badge>{source.source_type === 'uploaded_file' ? '系統上傳檔' : source.source_type === 'prepared_dataset' ? '整理資料集' : source.source_type === 'http_json' ? 'HTTP JSON API' : source.source_type === 'google_sheets' ? 'Google 試算表' : source.source_type === 'postgresql' ? 'PostgreSQL 資料庫' : source.source_type === 'sqlite' ? 'SQLite 資料庫' : source.source_type}</Badge><Badge tone={source.active ? 'good' : ''}>{source.active ? '已啟用' : '已停用'}</Badge></div><h3 style={{ marginTop: 16 }}>{source.name}</h3>
      <p className="muted" style={{ overflowWrap: 'anywhere' }}>{source.source_type === 'uploaded_file' ? `專案暫存檔 · ${source.config.upload_id}` : source.source_type === 'prepared_dataset' ? `專案保存 · Dataset ${source.config.dataset_id}` : source.source_type === 'http_json' ? `${source.config.base_url} · ${(source.config.resources || []).length} 個 API 資源` : source.config.path || (source.source_type === 'postgresql' ? `${source.config.host}:${source.config.port || 5432} / ${source.config.database}` : source.config.spreadsheet_id)}</p>
      {source.source_type === 'uploaded_file' && <p><Link to={`/data-import?project_id=${encodeURIComponent(projectId)}&upload_id=${encodeURIComponent(source.config.upload_id)}`}>查看上傳檔與整理預覽</Link></p>}
      <div className="source-profile-usage"><span>使用此來源</span>{!usage.data ? <span className="muted">{usage.error ? '無法讀取綁定' : '載入綁定…'}</span> : usedBy(source.id).length ? <div className="source-profile-entities">{usedBy(source.id).map((item) => <span key={item.entity}>{item.label || item.entity}</span>)}</div> : <span className="muted">尚無明確綁定的資料類型</span>}</div>
      <small aria-live="polite">{checks[source.id] || (source.source_type === 'http_json' && source.config.auth_type === 'none' ? '此 API 不需額外憑證' : source.credential_encryption_required ? '舊版憑證待加密 · 請設定平台加密金鑰後重新保存' : source.credential_configured ? '已設定憑證 · 尚未在本頁檢查連線' : '尚未設定憑證')}</small>
      <div className="actions source-card-actions">
        {source.source_type !== 'uploaded_file' && source.source_type !== 'prepared_dataset' && <button disabled={!!busy} onClick={() => { setError(''); setEditing({ ...source, config: { ...source.config, password: '', resources_json: JSON.stringify(source.config.resources || [], null, 2) } }); }}>編輯</button>}
        <button disabled={!!busy} onClick={() => action(source.id, () => test(source))}>{busy === source.id ? '處理中…' : '檢查連線'}</button>
        {!source.active && <button disabled={!!busy} onClick={() => action(source.id, () => mutate(`/builder/sources/${source.id}/active?active=true`, { method: 'POST' }, '來源已啟用。'))}>啟用</button>}
        <MoreMenu label={`資料來源「${source.name}」更多操作`} items={[
          source.active && { label: '停用來源', disabled: !!busy, onSelect: async () => {
            if (!(await confirmDialog({ title: `停用「${source.name}」？`, message: '停用後，使用這個來源的圖譜與 AI 查詢會暫時無法讀取資料。之後可以再啟用。', confirmLabel: '停用來源', danger: true }))) return;
            action(source.id, () => mutate(`/builder/sources/${source.id}/active?active=false`, { method: 'POST' }, '來源已停用。'));
          } },
          { label: '移除來源', danger: true, disabled: !!busy || !usage.data, onSelect: async () => {
            const entities = usedBy(source.id);
            if (!(await confirmDialog({ title: `移除「${source.name}」？`, message: `會一併移除使用這個來源的 ${entities.length} 個資料類型設定，以及相關的關係與概念對齊。原始資料不會刪除。`, confirmLabel: '移除來源', danger: true }))) return;
            action(source.id, () => mutate(`/builder/sources/${source.id}`, { method: 'DELETE' }, `來源已移除，並清理 ${entities.length} 個資料類型 Mapping；原始資料未刪除。`));
          } },
        ]} />
      </div>
    </article>)}</div> : !sources.error && (sources.keyword ? <Empty title="找不到符合的資料來源" /> : <Empty title="尚未連接資料來源" action={<Link className="button primary" to={`/data-import?project_id=${encodeURIComponent(projectId)}`}>先上傳表格資料</Link>}>可先上傳 CSV、TSV、XLSX，再確認加入此專案；也可到建置頁連接 SQLite、PostgreSQL 或 Google Sheets。</Empty>)}
    <ProjectListPagination list={sources} />
    {editing && <section className="card" style={{ marginTop: 24 }}><PageHeader title={`編輯 ${editing.name}`} description={`來源類型：${editing.source_type}。儲存會更新現有連線設定。`} />
      <form onSubmit={save}><div className="form-grid"><label>名稱<input required maxLength={120} value={editing.name} onChange={(e) => setEditing({ ...editing, name: e.target.value })} /></label>
        {(fields[editing.source_type] || []).map(([key, label, type]) => <label key={key}>{label}<input type={type} required={!['credential_ref'].includes(key)} min={type === 'number' ? 1 : undefined} max={type === 'number' ? 65535 : undefined} value={editing.config[key] ?? ''} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, [key]: e.target.value } })} /></label>)}
        {editing.source_type === 'http_json' && <label>驗證方式<select value={editing.config.auth_type || 'none'} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, auth_type: e.target.value } })}><option value="none">無驗證</option><option value="bearer">Bearer Token</option><option value="api_key">API Key</option><option value="basic">Basic 帳密</option></select></label>}
        {editing.source_type === 'http_json' && <label className="form-grid-wide">API 資源設定（JSON）<textarea required rows="12" value={editing.config.resources_json || '[]'} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, resources_json: e.target.value } })} /></label>}
        {editing.source_type === 'http_json' && editing.config.auth_type === 'bearer' && <label>更換 Bearer Token<input type="password" autoComplete="new-password" value={editing.config.api_token || ''} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, api_token: e.target.value } })} /></label>}
        {editing.source_type === 'http_json' && editing.config.auth_type === 'api_key' && <label>更換 API Key<input type="password" autoComplete="new-password" value={editing.config.api_token || ''} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, api_token: e.target.value } })} /></label>}
        {editing.source_type === 'http_json' && editing.config.auth_type === 'basic' && <><label>更換 API 帳號<input value={editing.config.api_username || ''} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, api_username: e.target.value } })} /></label><label>更換 API 密碼<input type="password" autoComplete="new-password" value={editing.config.api_password || ''} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, api_password: e.target.value } })} /></label></>}
        {editing.source_type === 'postgresql' && <label>更換 PostgreSQL 密碼<input type="password" autoComplete="new-password" value={editing.config.password || ''} onChange={(e) => setEditing({ ...editing, config: { ...editing.config, password: e.target.value } })} /></label>}
        {editing.source_type === 'google_sheets' && <label>更換 Google Service Account JSON<input type="file" accept=".json,application/json" onChange={async (e) => {
          const file = e.target.files?.[0]; if (!file) return;
          try {
            const text = await file.text(); const parsed = JSON.parse(text);
            if (parsed.type !== 'service_account' || !parsed.client_email || !parsed.private_key) throw new Error('請選擇有效的 Service Account JSON 憑證檔。');
            setEditing((current) => ({ ...current, config: { ...current.config, service_account_json: text } })); setError('');
          } catch (error) { setError(error.message || '無法讀取憑證檔。'); }
        }} /></label>}
      </div>{editing.source_type === 'postgresql' && <p className="muted" style={{ marginTop: 14 }}>輸入新密碼會加密保存；留白沿用已保存的密碼。伺服器環境變數憑證仍可使用 credential reference。</p>}
      {editing.source_type === 'google_sheets' && <p className="muted" style={{ marginTop: 14 }}>上傳新的 Service Account JSON 會加密保存；留白沿用目前憑證。憑證不會從伺服器回傳。</p>}
      {editing.source_type === 'http_json' && <p className="muted" style={{ marginTop: 14 }}>只支援公開 HTTPS GET API。設定中的資源陣列可修改；新憑證會加密保存，留白沿用目前憑證。</p>}
      <div className="actions" style={{ marginTop: 18 }}><button className="primary" disabled={!!busy}>儲存設定</button><button type="button" disabled={!!busy} onClick={() => setEditing(null)}>取消</button></div></form>
    </section>}
  </div>;
}
