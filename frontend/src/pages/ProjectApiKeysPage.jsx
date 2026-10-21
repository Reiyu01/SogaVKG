import { useState } from 'react';
import { useParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, PageHeader } from '../ui';
import { request, useResource } from '../api';

export default function ProjectApiKeysPage() {
  const { projectId } = useParams();
  const resource = useResource(`/auth/projects/${encodeURIComponent(projectId)}/api-keys`);
  const [name, setName] = useState('');
  const [expiresInDays, setExpiresInDays] = useState('90');
  const [revealedKey, setRevealedKey] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  async function createKey(event) {
    event.preventDefault();
    if (busy) return;
    setBusy(true); setError(''); setNotice(''); setRevealedKey('');
    try {
      const result = await request(`/auth/projects/${encodeURIComponent(projectId)}/api-keys`, {
        method: 'POST', body: JSON.stringify({ name: name.trim(), expires_in_days: Number(expiresInDays) }),
      });
      setRevealedKey(result.api_key); setName(''); resource.reload();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function revoke(key) {
    if (!window.confirm(`確定撤銷「${key.name}」？使用此 Key 的系統將立即無法呼叫 API。`)) return;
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

  const endpoint = `${window.location.origin}/api/v1/projects/${encodeURIComponent(projectId)}/query`;
  return <div className="page">
    <PageHeader eyebrow="API INTEGRATION" title="外部系統 API" description="為外部服務建立專案限定的查詢憑證。Key 只會在建立時顯示一次，請勿放入瀏覽器程式碼或版本庫。" />
    <Notice error={error || resource.error} onRetry={resource.error ? resource.reload : undefined} />
    <Notice>{notice}</Notice>
    <section className="card">
      <h2>建立查詢 API Key</h2>
      <p className="muted">此 Key 只能查詢目前專案，不能讀取其他專案或修改資料；每把 Key 每分鐘最多呼叫 30 次。</p>
      <form onSubmit={createKey}>
        <div className="form-grid">
          <label>用途名稱<input required minLength={1} maxLength={100} value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：校務入口網站" /></label>
          <label>有效期限<select value={expiresInDays} onChange={(event) => setExpiresInDays(event.target.value)}><option value="30">30 天</option><option value="90">90 天</option><option value="180">180 天</option><option value="365">365 天</option></select></label>
        </div>
        <div className="actions" style={{ marginTop: 16 }}><button className="primary" disabled={busy}>{busy ? '處理中…' : '建立 API Key'}</button></div>
      </form>
      {revealedKey && <div className="notice" role="alert" style={{ marginTop: 16 }}>
        <strong>請現在複製並安全保存。離開此頁後將無法再次查看完整 Key。</strong>
        <code style={{ display: 'block', overflowWrap: 'anywhere', padding: 12, marginTop: 8, background: '#fff' }}>{revealedKey}</code>
        <button style={{ marginTop: 8 }} onClick={copyKey}>複製 Key</button>
        <p className="muted">呼叫端請將它存入環境變數或 Secret Manager，使用 `Authorization: Bearer &lt;API_KEY&gt;` 傳送。</p>
      </div>}
    </section>

    <section className="card" style={{ marginTop: 20 }}>
      <div className="row-between"><h2>API Keys</h2><Badge>{resource.data?.api_keys?.length || 0} 把</Badge></div>
      {resource.loading ? <Loading /> : resource.data?.api_keys?.length ? <div className="table-scroll"><table><thead><tr><th>用途</th><th>Key 前綴</th><th>權限</th><th>到期時間</th><th>上次使用</th><th>狀態</th><th>操作</th></tr></thead><tbody>
        {resource.data.api_keys.map((key) => <tr key={key.id}><td>{key.name}</td><td><code>{key.token_prefix}…</code></td><td>{key.scopes.join(', ')}</td><td>{new Date(key.expires_at).toLocaleString()}</td><td>{key.last_used_at ? new Date(key.last_used_at).toLocaleString() : '尚未使用'}</td><td><Badge tone={key.revoked_at || new Date(key.expires_at) <= new Date() ? 'warning' : 'good'}>{key.revoked_at ? '已撤銷' : new Date(key.expires_at) <= new Date() ? '已過期' : '有效'}</Badge></td><td>{!key.revoked_at && new Date(key.expires_at) > new Date() && <button className="danger" disabled={busy} onClick={() => revoke(key)}>撤銷</button>}</td></tr>)}
      </tbody></table></div> : <Empty title="尚未建立 API Key">建立後，外部系統即可用限定此專案的 Key 呼叫 AI 查詢 API。</Empty>}
    </section>

    <section className="card" style={{ marginTop: 20 }}>
      <h2>呼叫方式</h2>
      <p className="muted">使用 HTTPS 發送 POST。請勿把 Key 放在 URL、前端程式碼或日誌中。</p>
      <pre style={{ overflowX: 'auto', padding: 16, background: '#f5f7fa', borderRadius: 8 }}><code>{`curl -X POST '${endpoint}' \\\n  -H 'Authorization: Bearer $SOGAVKG_API_KEY' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"question":"有哪些尚未完成的維護工單？"}'`}</code></pre>
    </section>
  </div>;
}
