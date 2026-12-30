import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, SearchField, ToastNotice } from '../ui';
import { invalidateProjectView, request, useResource, useUnsavedChanges } from '../api';
import { confirmDialog } from '../feedback';

const changeLabels = { added: '新增', modified: '修改', removed: '移除' };
const changeTones = { added: 'good', removed: 'warning' };

export default function MappingYamlPage() {
  const { projectId } = useParams();
  const [params] = useSearchParams();
  const entity = params.get('entity') || '';
  const base = `/builder/projects/${encodeURIComponent(projectId)}/mapping-yaml`;
  const model = useResource(`${base}${entity ? `?entity=${encodeURIComponent(entity)}` : ''}`, { keepData: true, timeoutMs: 45000 });
  // The text belongs to the version it was loaded from; a later save by someone else must not slip in unnoticed.
  const [loaded, setLoaded] = useState(null);
  const [text, setText] = useState('');
  const [importing, setImporting] = useState(false);
  const [sourceMap, setSourceMap] = useState({});
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [keyword, setKeyword] = useState('');
  const gutter = useRef(null);
  const result = useRef(null);

  const original = importing ? '' : loaded?.yaml || '';
  const dirty = !!loaded && text !== original;
  useUnsavedChanges(dirty);
  useEffect(() => {
    if (!model.data) return;
    setLoaded(model.data); setText(model.data.yaml); setImporting(false); setSourceMap({}); setReport(null);
  }, [model.data]);
  useEffect(() => { if (report) result.current?.scrollIntoView({ block: 'nearest', behavior: 'smooth' }); }, [report]);

  const lineNumbers = useMemo(() => Array.from({ length: text.split('\n').length }, (_, index) => index + 1).join('\n'), [text]);
  const entities = loaded?.entities || [];
  const search = keyword.trim().toLocaleLowerCase();
  const visible = entities.filter((item) => !search || `${item.label} ${item.entity}`.toLocaleLowerCase().includes(search));
  const current = entities.find((item) => item.entity === entity);
  const title = importing ? '貼上匯入' : entity ? current?.label || entity : '整個專案';

  function edit(value) { setText(value); setReport(null); setError(''); }
  async function discard() {
    return !dirty || confirmDialog({ title: '放棄尚未儲存的內容？', message: '編輯器裡的變更會消失。', confirmLabel: '放棄變更', danger: true });
  }
  async function startImport() {
    if (!(await discard())) return;
    setImporting(true); edit(''); setSourceMap({});
  }
  async function reload() {
    if (!(await discard())) return;
    setError(''); model.reload();
  }
  // The link to the scope that is already open does not navigate, so close the import here.
  function leaveImport(target) { if (importing && target === entity) reload(); }
  async function copy() {
    try { await navigator.clipboard.writeText(text); setNotice(''); setTimeout(() => setNotice('已複製 YAML。')); }
    catch { setError('無法存取剪貼簿，請直接選取 YAML 複製。'); }
  }
  function download() {
    const link = document.createElement('a');
    link.href = URL.createObjectURL(new Blob([text], { type: 'text/yaml;charset=utf-8' }));
    link.download = `${entity || 'data-model'}.yaml`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href));
  }
  const body = (map) => JSON.stringify({
    yaml_text: text, scope: importing || entity ? 'entities' : 'project', source_map: map, base_revision: loaded.revision,
  });
  async function check(map = sourceMap) {
    setBusy('check'); setError(''); setNotice('');
    try {
      const next = await request(`${base}/check`, { method: 'POST', body: body(map) });
      setReport(next);
      // With a single source there is nothing to choose; the person still sees and confirms it.
      const selected = Object.fromEntries(next.sources_required.map((item) => [item.source_id, item.selected || (next.sources.length === 1 ? next.sources[0].id : '')]));
      setSourceMap(selected);
    } catch (cause) { setReport(null); setError(cause.message); }
    finally { setBusy(''); }
  }
  async function publish() {
    setBusy('save'); setError('');
    try {
      const saved = await request(base, { method: 'PUT', body: body(sourceMap) });
      setNotice(`已儲存並發布 v${saved.mapping_version.version}。${saved.backup_version ? `修改前的內容保留在 v${saved.backup_version.version}。` : ''}`);
      setText(original); setReport(null);
      invalidateProjectView(projectId, { clearDraft: true });
      model.reload();
    } catch (cause) { setReport(null); setError(cause.message); }
    finally { setBusy(''); }
  }

  if (!loaded) return model.error ? <Notice error={model.error} onRetry={model.reload} /> : <Loading text="正在讀取 YAML…" />;
  const waitingForSource = report?.status === 'sources_required';
  const mapped = report?.sources_required?.every((item) => sourceMap[item.source_id]);
  return <section className="yaml-workspace">
    <ToastNotice message={notice} />
    <aside className="yaml-entities" aria-label="選擇要編輯的範圍">
      {entities.length > 8 && <SearchField label="搜尋資料類型" placeholder="搜尋資料類型" value={keyword} onChange={setKeyword} />}
      <nav>
        <Link className={!importing && !entity ? 'active' : ''} to="?tab=yaml" onClick={() => leaveImport('')}>整個專案<small>{entities.length} 個資料類型</small></Link>
        {visible.map((item) => <Link key={item.entity} className={!importing && item.entity === entity ? 'active' : ''} to={`?tab=yaml&entity=${encodeURIComponent(item.entity)}`} onClick={() => leaveImport(item.entity)}>{item.label}<small>{item.entity}</small></Link>)}
        {search && !visible.length && <p className="muted">找不到符合的資料類型</p>}
      </nav>
    </aside>
    <div className="yaml-main">
      <div className="row-between yaml-toolbar"><h2>{title}</h2><div className="actions">
        <button type="button" disabled={!text || !!busy} onClick={copy}>{!importing && !entity ? '複製全部' : '複製'}</button>
        <button type="button" disabled={!text || !!busy} onClick={download}>下載</button>
        {importing ? <button type="button" disabled={!!busy} onClick={reload}>取消匯入</button> : <button type="button" disabled={!!busy} onClick={startImport}>貼上匯入</button>}
      </div></div>
      <p className="muted yaml-hint">{importing ? '貼上從其他專案複製的 YAML。代號相同的資料類型會更新，其他資料類型不受影響。'
        : entity ? '只會更新這個資料類型。' : '這裡是整個專案的模型。從內容中刪掉的資料類型，儲存後也會從專案移除。'}主機、帳號和密碼不在 YAML 裡，請到<Link to={`/projects/${projectId}/sources`}>資料來源</Link>設定。</p>
      <Notice error={error || model.error} onRetry={model.error ? model.reload : undefined} />
      {!entities.length && !importing ? <Empty title="這個專案還沒有資料模型" action={<button type="button" className="primary" onClick={startImport}>貼上匯入</button>}>可以貼上從其他專案複製的 YAML，或先從來源建立資料類型。</Empty> : <>
        <div className="yaml-editor">
          <pre ref={gutter} aria-hidden="true">{lineNumbers}</pre>
          <textarea aria-label={`${title} YAML`} value={text} disabled={busy === 'save'} spellCheck={false} autoCapitalize="off" autoCorrect="off" wrap="off"
            placeholder={importing ? '在這裡貼上 YAML' : ''} onChange={(event) => edit(event.target.value)}
            onScroll={(event) => { if (gutter.current) gutter.current.scrollTop = event.target.scrollTop; }} />
        </div>
        {!report && <div className="actions yaml-actions">
          <button type="button" className="primary" disabled={!text.trim() || !!busy || model.loading} onClick={() => check()}>{busy === 'check' ? '檢查中…' : '儲存並發布'}</button>
          {dirty && !importing && <button type="button" disabled={!!busy} onClick={() => edit(original)}>還原變更</button>}
          <small className="muted">會先檢查來源的資料表和欄位，並列出變更讓你確認。</small>
        </div>}
      </>}
      {report && <section className="card yaml-report" ref={result} aria-live="polite">
        {report.sources_required.length > 0 && <>
          <h3>原本的來源要對應到哪個來源？</h3>
          <p className="muted">YAML 使用的來源不在這個專案裡，請選擇這個專案要改用的來源。</p>
          {report.sources.length ? <div className="form-grid">{report.sources_required.map((item) => <label key={item.source_id}>{item.name || (item.source_id ? '未命名的來源' : '沒有指定來源')}
            <select value={sourceMap[item.source_id] || ''} disabled={!!busy} onChange={(event) => { const map = { ...sourceMap, [item.source_id]: event.target.value }; setSourceMap(map); setReport({ ...report, status: 'sources_required', errors: [], warnings: [], changes: [] }); }}>
              <option value="">選擇來源</option>{report.sources.map((source) => <option key={source.id} value={source.id}>{source.name}</option>)}
            </select><small className="muted">資料表：{item.tables.join('、') || '未指定'}</small></label>)}</div>
            : <Notice error="這個專案還沒有可用的資料來源，請先到「資料來源」新增。" />}
        </>}
        {report.errors.length > 0 && <><h3>有 {report.errors.length} 個問題需要修正</h3><ul className="yaml-errors">{report.errors.map((item) => <li key={item}>{item}</li>)}</ul></>}
        {report.warnings.length > 0 && <ul className="yaml-warnings">{report.warnings.map((item) => <li key={item}>{item}</li>)}</ul>}
        {report.status === 'unchanged' && <p>內容和目前發布的版本相同，不需要儲存。</p>}
        {report.status === 'ready' && <><h3>{report.changes.length ? `確認 ${report.changes.length} 個資料類型的變更` : '目前的模型尚未發布'}</h3>
          {report.changes.length > 0 && <div className="table-scroll yaml-changes"><table><thead><tr><th>資料類型</th><th>變更</th><th>內容</th></tr></thead><tbody>
            {report.changes.map((item) => <tr key={item.entity}><td>{item.label}<div><small className="muted">{item.entity}</small></div></td><td><Badge tone={changeTones[item.change]}>{changeLabels[item.change]}</Badge></td><td>{item.details.join('、') || '整個資料類型'}</td></tr>)}
          </tbody></table></div>}
          <p className="muted">發布後會立即用於知識圖譜和 AI 查詢。需要時可以到「版本紀錄」還原修改前的版本。</p></>}
        <div className="actions">
          {waitingForSource && report.sources.length > 0 && <button type="button" className="primary" disabled={!mapped || !!busy} onClick={() => check()}>{busy ? '檢查中…' : '繼續檢查'}</button>}
          {waitingForSource && !report.sources.length && <Link className="button primary" to={`/projects/${projectId}/sources`}>前往資料來源</Link>}
          {report.status === 'ready' && <button type="button" className="primary" disabled={!!busy} onClick={publish}>{busy ? '發布中…' : '確認發布'}</button>}
          {report.status === 'invalid' && <button type="button" className="primary" disabled={!!busy} onClick={() => check()}>{busy ? '檢查中…' : '重新檢查'}</button>}
          <button type="button" disabled={!!busy} onClick={() => setReport(null)}>返回編輯</button>
        </div>
      </section>}
    </div>
  </section>;
}
