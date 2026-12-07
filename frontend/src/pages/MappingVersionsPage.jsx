import { useRef, useState } from 'react';
import { useParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, ToastNotice } from '../ui';
import { invalidateProjectView, request, useResource } from '../api';
import { modelDiff } from '../modelInsights';
import { confirmDialog } from '../feedback';

export default function MappingVersionsPage() {
  const { projectId } = useParams();
  const versions = useResource(`/builder/projects/${projectId}/mapping-versions`);
  const [selected, setSelected] = useState(null);
  const current = useResource(selected ? `/builder/mappings?project_id=${projectId}` : null, { timeoutMs: 45000 });
  const alignments = useResource(selected ? `/builder/entity-alignments?project_id=${projectId}` : null, { timeoutMs: 20000 });
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const requestNumber = useRef(0);
  async function open(version) {
    const number = ++requestNumber.current; setError(''); setSelected(null); setBusy(true);
    try { const result = await request(`/builder/projects/${projectId}/mapping-versions/${version}`); if (number === requestNumber.current) setSelected(result); }
    catch (e) { if (number === requestNumber.current) setError(e.message); }
    finally { if (number === requestNumber.current) setBusy(false); }
  }
  const differences = selected && current.data ? modelDiff(current.data.mappings, selected.mappings) : [];
  async function restore() {
    if (!(await confirmDialog({ title: `還原到 v${selected.version}？`, message: '目前已儲存的資料模型、概念對齊與本機建置草稿都會被這個版本取代，之後的查詢也會使用它。原始資料不會變更。', confirmLabel: '還原此版本', danger: true }))) return;
    setBusy(true); setError(''); setNotice('');
    try {
      await request(`/builder/projects/${projectId}/mapping-versions/${selected.version}/restore`, { method: 'POST' });
      invalidateProjectView(projectId, { clearDraft: true }); current.reload(); alignments.reload();
      setNotice(`已還原 v${selected.version}。請到「檢查與發布」檢查目前來源是否仍符合模型。`);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <section><h2>版本紀錄</h2><p className="muted">比較指定版本與目前設定，還原前確認資料類型、關係與概念對齊的影響。</p>
    <Notice error={error || versions.error || current.error || alignments.error} onRetry={versions.error || current.error || alignments.error ? () => { versions.reload(); current.reload(); alignments.reload(); } : undefined} /><ToastNotice message={notice} />
    {versions.loading ? <Loading /> : versions.data?.versions?.length ? <div className="actions">{versions.data.versions.map((version) => <button disabled={busy} key={version.id} onClick={() => open(version.version)}>v{version.version} · {new Date(version.created_at).toLocaleString()}</button>)}</div> : <Empty title="尚無發布版本">在「檢查與發布」建立第一個模型版本。</Empty>}
    {busy && <Loading text="正在處理版本…" />}
    {selected && <section className="card" style={{ marginTop: 22 }}><div className="row-between"><h3>還原 v{selected.version} 的變更預覽</h3><Badge>{differences.length} 個資料類型異動</Badge></div>
      {current.loading || alignments.loading ? <Loading /> : <><div className="table-scroll"><table><thead><tr><th>資料類型</th><th>異動</th><th>範圍</th></tr></thead><tbody>{differences.map((item) => <tr key={item.entity}><td>{item.entity}</td><td>{item.change}</td><td>{item.details || '整個資料類型'}</td></tr>)}</tbody></table></div>{!differences.length && <p className="muted">資料類型與欄位設定相同。</p>}
        <p className="muted" style={{ marginTop: 16 }}>概念對齊將從目前 {alignments.data?.alignments?.length ?? 0} 筆，替換為此版本的 {selected.entity_alignments?.length ?? 0} 筆。</p>
        <details><summary>檢視版本完整內容</summary><pre>{JSON.stringify({ mappings: selected.mappings, identity_mappings: selected.entity_alignments }, null, 2)}</pre></details>
        <button style={{ marginTop: 18 }} className="primary" disabled={busy || !!current.error || !!alignments.error} onClick={restore}>還原此版本設定</button></>}
    </section>}
  </section>;
}
