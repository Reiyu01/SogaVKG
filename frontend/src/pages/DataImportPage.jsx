import { useEffect, useMemo, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, PageHeader } from '../ui';
import { request, useResource } from '../api';

const display = (value) => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const keyOf = (item) => `${item.operation}:${item.column}`;

function PreviewTable({ title, rows }) {
  const columns = [...new Set((rows || []).flatMap((row) => Object.keys(row)))];
  return <section className="card"><h3>{title}</h3>{rows?.length ? <div className="table-scroll"><table><thead><tr>{columns.map((column) => <th key={column}>{column === '_preview_platform_id' ? '平台識別碼（預覽）' : column}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{columns.map((column) => <td key={column}>{display(row[column])}</td>)}</tr>)}</tbody></table></div> : <p className="muted">沒有可預覽的資料列。</p>}</section>;
}

export default function DataImportPage() {
  const [params, setParams] = useSearchParams();
  const projects = useResource('/builder/projects');
  const projectId = (projects.data?.projects || []).some((item) => item.id === params.get('project_id')) ? params.get('project_id') : projects.data?.projects?.[0]?.id || '';
  const importsPath = projectId ? `/builder/projects/${encodeURIComponent(projectId)}/imports` : '/builder/projects/none/imports';
  const imports = useResource(importsPath);
  const sources = useResource(projectId ? `/builder/sources?project_id=${encodeURIComponent(projectId)}` : '/builder/sources?project_id=none');
  const [uploadId, setUploadId] = useState(params.get('upload_id') || '');
  const [sourceMode, setSourceMode] = useState('upload');
  const [sourceId, setSourceId] = useState('');
  const [sourceSchema, setSourceSchema] = useState(null);
  const [tableName, setTableName] = useState('');
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [consent, setConsent] = useState(false);
  const [analysis, setAnalysis] = useState(null);
  const [preview, setPreview] = useState(null);
  const [transforms, setTransforms] = useState([]);
  const [generateId, setGenerateId] = useState(false);
  const [entityName, setEntityName] = useState('');
  const [keyStrategy, setKeyStrategy] = useState('snapshot');
  const [identityColumns, setIdentityColumns] = useState([]);
  const [registering, setRegistering] = useState(false);
  const [registeredSource, setRegisteredSource] = useState(null);
  const [includeSamples, setIncludeSamples] = useState(false);
  const [keyChecks, setKeyChecks] = useState({});
  const upload = (imports.data?.imports || []).find((item) => item.id === uploadId);
  const selectedSource = (sources.data?.sources || []).find((item) => item.id === sourceId);
  const tables = sourceMode === 'upload' ? upload?.tables || [] : sourceSchema?.tables || [];
  const selectedTable = tables.find((item) => item.name === tableName) || tables[0];
  const suggestions = analysis?.suggestions;
  const relationSuggestionIds = useMemo(() => new Set((suggestions?.relation_suggestions || []).map((item) => item.candidate_id)), [suggestions]);

  useEffect(() => {
    if (!projects.loading && projectId && params.get('project_id') !== projectId) setParams({ project_id: projectId }, { replace: true });
  }, [projects.loading, projectId, params, setParams]);
  useEffect(() => {
    const found = (imports.data?.imports || []).find((item) => item.id === params.get('upload_id'));
    const chosen = found || imports.data?.imports?.[0];
    if (chosen && chosen.id !== uploadId) setUploadId(chosen.id);
  }, [imports.data, params, uploadId]);
  useEffect(() => {
    if (!upload) return;
    if (!upload.tables.some((item) => item.name === tableName)) setTableName(upload.tables[0]?.name || '');
  }, [upload, tableName]);
  useEffect(() => {
    if (projectId && uploadId) setParams({ project_id: projectId, upload_id: uploadId }, { replace: true });
  }, [projectId, uploadId, setParams]);

  async function uploadFile() {
    if (!file || !projectId || busy) return;
    setBusy(true); setError(''); setAnalysis(null); setPreview(null);
    try {
      const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/imports`, {
        method: 'POST', body: file,
        headers: { 'Content-Type': file.type || 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
      });
      setUploadId(result.id); setTableName(result.tables?.[0]?.name || ''); setFile(null); setConsent(false); setRegisteredSource(null); imports.reload();
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function analyze() {
    if (!projectId || (sourceMode === 'upload' ? !uploadId : !sourceId) || !selectedTable || !consent || busy) return;
    setBusy(true); setError(''); setAnalysis(null); setPreview(null);
    try {
      const path = sourceMode === 'upload'
        ? `/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(uploadId)}/preflight`
        : `/builder/projects/${encodeURIComponent(projectId)}/data-preflight`;
      const payload = sourceMode === 'upload' ? { table: selectedTable.name, include_samples: includeSamples } : { source_id: sourceId, table: selectedTable.name, include_samples: includeSamples };
      const result = await request(path, { method: 'POST', body: JSON.stringify(payload) });
      setAnalysis(result);
      setTransforms((result.suggestions?.cleanup_suggestions || []).filter((item) => item.apply_by_default).map((item) => ({ operation: item.operation, column: item.column })));
      setGenerateId(Boolean(result.suggestions?.primary_key?.generate_platform_id)); setPreview(result.preview);
      setEntityName(result.suggestions?.entity?.name || selectedTable.name.replace(/[^A-Za-z0-9]+(.)?/g, (_, next) => next ? next.toUpperCase() : '').replace(/^[^A-Za-z]+/, '') || 'Record');
      const suggestedKey = result.suggestions?.primary_key?.column;
      setIdentityColumns(suggestedKey ? [suggestedKey] : []);
      setKeyStrategy(suggestedKey ? 'stable' : 'snapshot'); setKeyChecks({});
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function refreshPreview() {
    if (!analysis || busy) return;
    setBusy(true); setError('');
    try {
      const path = sourceMode === 'upload'
        ? `/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(uploadId)}/preview`
        : `/builder/projects/${encodeURIComponent(projectId)}/data-preflight/preview`;
      const payload = sourceMode === 'upload' ? { table: selectedTable.name, transformations: transforms, generate_platform_id: generateId }
        : { source_id: sourceId, table: selectedTable.name, transformations: transforms, generate_platform_id: generateId };
      const result = await request(path, { method: 'POST', body: JSON.stringify(payload) });
      setPreview(result);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function registerSource() {
    if (!analysis || (sourceMode === 'upload' ? !upload : !selectedSource) || !selectedTable || !entityName.trim() || registering || (keyStrategy === 'stable' && !identityCheck?.valid_primary_key)) return;
    setRegistering(true); setError('');
    try {
      const path = sourceMode === 'upload'
        ? `/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(uploadId)}/register`
        : `/builder/projects/${encodeURIComponent(projectId)}/data-preflight/confirm`;
      const payload = sourceMode === 'upload'
        ? { table: selectedTable.name, transformations: transforms, generate_platform_id: false, entity_name: entityName.trim(), key_strategy: keyStrategy, identity_columns: identityColumns }
        : { source_id: sourceId, table: selectedTable.name, transformations: transforms, entity_name: entityName.trim(), key_strategy: keyStrategy, identity_columns: identityColumns };
      const result = await request(path, { method: 'POST', body: JSON.stringify(payload) });
      setRegisteredSource(result);
      if (sourceMode === 'upload') imports.reload(); else sources.reload();
    } catch (e) { setError(e.message); }
    finally { setRegistering(false); }
  }

  async function loadSavedSource(id) {
    setSourceId(id); setSourceSchema(null); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null);
    if (!id) return;
    setBusy(true); setError('');
    try {
      const result = await request(`/builder/sources/${encodeURIComponent(id)}/schema?project_id=${encodeURIComponent(projectId)}`, { method: 'POST' });
      setSourceSchema(result); setTableName(result.tables?.[0]?.name || '');
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  const identityCheckKey = `${sourceMode}:${sourceMode === 'upload' ? uploadId : sourceId}:${selectedTable?.name}:${[...identityColumns].sort().join('|')}`;
  const identityCheck = keyChecks[identityCheckKey];

  async function checkPrimaryKey(columns) {
    const selected = Array.isArray(columns) ? [...new Set(columns)].sort() : [columns];
    const key = `${sourceMode}:${sourceMode === 'upload' ? uploadId : sourceId}:${selectedTable.name}:${selected.join('|')}`;
    setKeyChecks((current) => ({ ...current, [key]: { loading: true } }));
    try {
      const path = sourceMode === 'upload'
        ? `/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(uploadId)}/key-check`
        : `/builder/projects/${encodeURIComponent(projectId)}/data-preflight/key-check`;
      const payload = sourceMode === 'upload' ? { table: selectedTable.name, columns: selected, column: selected.length === 1 ? selected[0] : null, transformations: transforms }
        : { source_id: sourceId, table: selectedTable.name, columns: selected, column: selected.length === 1 ? selected[0] : null, transformations: transforms };
      const result = await request(path, { method: 'POST', body: JSON.stringify(payload) });
      setKeyChecks((current) => ({ ...current, [key]: result }));
    } catch (e) { setKeyChecks((current) => ({ ...current, [key]: { error: e.message } })); }
  }

  async function deleteUpload(item) {
    if (!window.confirm(`刪除暫存檔「${item.name}」第 ${item.revision || 1} 版？這會刪除系統保存的原始檔。`)) return;
    setBusy(true); setError('');
    try {
      await request(`/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
      imports.reload();
      if (item.id === uploadId) { setUploadId(''); setAnalysis(null); setPreview(null); setRegisteredSource(null); }
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  function toggleTransform(item) {
    setTransforms((current) => current.some((value) => keyOf(value) === keyOf(item)) ? current.filter((value) => keyOf(value) !== keyOf(item)) : [...current, { operation: item.operation, column: item.column }]);
  }

  if (projects.loading) return <main className="page"><Loading /></main>;
  if (!projectId) return <main className="page"><PageHeader eyebrow="DATA IMPORT" title="資料導入" description="先上傳表格，再檢查資料並預覽 AI 建議。" /><Empty title="目前沒有可使用的專案">請先建立專案或請管理者將你加入專案。</Empty></main>;

  return <main className="page">
    <PageHeader eyebrow="DATA IMPORT · PREVIEW BEFORE BUILD" title="資料導入" description="無論使用上傳檔或既有資料來源，都先檢查資料、確認主鍵與整理預覽，再進入 Mapping 建置。" />
    <details className="card" style={{ marginBottom: 20 }}><summary>資料導入 SOP 與確認順序</summary><ol style={{ marginBottom: 0 }}>
      <li>選擇上傳檔或專案已有的資料來源；確認後會將整理結果保存為專案資料集，原始來源保持不變。</li>
      <li>選擇工作表／資料表，檢查欄名、空值、唯一性、型態和前後空白；大表的主鍵候選可做全表驗證。</li>
      <li>確認主鍵策略與跨表關係候選；AI 只提出建議，不會自動補外鍵或建 Mapping。</li>
      <li>比較原始資料和整理預覽，再前往資料模型設定 Mapping。</li>
    </ol><p className="muted">確認後會保存整理資料集與正式主鍵；外部來源要更新時需重新執行導入確認。上傳檔以版本快照管理。兩者都不會立即建置圖譜或回寫原始資料。</p></details>
    <section className="card">
      <h2>1. 選擇專案與資料來源</h2>
      <div className="form-grid">
        <label>專案<select value={projectId} onChange={(event) => { setUploadId(''); setSourceId(''); setSourceSchema(null); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null); setParams({ project_id: event.target.value }); }}>
          {(projects.data?.projects || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>資料來源類型<select value={sourceMode} onChange={(event) => { const next = event.target.value; setSourceMode(next); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null); setSourceSchema(null); if (next === 'source' && sourceId) loadSavedSource(sourceId); }}><option value="upload">上傳新檔案</option><option value="source">使用已設定來源</option></select></label>
      </div>
      {sourceMode === 'upload' ? <>
      <label style={{ display: 'block', marginTop: 16 }}>選擇表格檔案<input type="file" accept=".csv,.tsv,.xlsx,text/csv,text/tab-separated-values,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(event) => { setFile(event.target.files?.[0] || null); setConsent(false); setAnalysis(null); setPreview(null); }} /></label>
      <p className="muted">支援 CSV、TSV、XLSX，單檔上限 20 MB。上傳後保存在專案暫存區。</p>
      <div className="actions"><button className="primary" disabled={!file || busy} onClick={uploadFile}>{busy ? '處理中…' : '上傳至專案'}</button></div>
      <h3 style={{ marginTop: 24 }}>暫存檔案管理</h3>
      {imports.loading ? <Loading text="載入專案檔案…" /> : imports.data?.imports?.length ? <div className="table-scroll"><table><thead><tr><th>檔案 / 版本</th><th>工作表</th><th>大小</th><th>上傳時間</th><th>來源狀態</th><th>操作</th></tr></thead><tbody>{imports.data.imports.map((item) => <tr key={item.id}><td>{item.name} · v{item.revision || 1}{item.supersedes_id ? <small className="muted" style={{ display: 'block' }}>取代前版 {item.supersedes_id.slice(0, 8)}</small> : null}</td><td>{item.tables?.map((table) => table.name).join('、') || '—'}</td><td>{Math.ceil(item.size_bytes / 1024)} KB</td><td>{new Date(item.created_at).toLocaleString()}</td><td>{item.source_id ? '已加入來源' : '暫存'}</td><td><button disabled={busy} onClick={() => deleteUpload(item)}>刪除</button></td></tr>)}</tbody></table></div> : <Empty title="這個專案還沒有暫存檔案">上傳一份 CSV、TSV 或 XLSX 開始資料檢查。</Empty>}
      {imports.data?.imports?.length ? <div className="form-grid" style={{ marginTop: 16 }}>
        <label>暫存檔案<select value={uploadId} onChange={(event) => { setUploadId(event.target.value); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null); }}>
          {imports.data.imports.map((item) => <option value={item.id} key={item.id}>{item.name} · v{item.revision || 1}{item.source_id ? ' · 已加入來源' : ''}</option>)}
        </select></label>
        <label>工作表／資料表<select value={selectedTable?.name || ''} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setPreview(null); setConsent(false); setKeyChecks({}); }}>
          {tables.map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count} 列{upload?.registered_tables?.includes(item.name) ? ' · 已保存整理規則' : ''}）</option>)}
        </select></label>
      </div> : null}
      {sourceMode === 'upload' && tables.length > 1 && <p className="muted">此檔案包含 {tables.length} 張表；請逐張分析並確認。跨表關係候選會參考同一檔案的其他工作表，整理規則會分別保存。</p>}
      </> : <>
        <div className="form-grid" style={{ marginTop: 16 }}>
        <label>專案資料來源<select value={sourceId} onChange={(event) => loadSavedSource(event.target.value)}><option value="">選擇一個已啟用來源</option>{(sources.data?.sources || []).filter((item) => item.active && item.source_type !== 'prepared_dataset').map((item) => <option key={item.id} value={item.id}>{item.name}（{item.source_type === 'uploaded_file' ? '系統上傳檔' : item.source_type}）</option>)}</select></label>
          <label>資料表／工作表<select value={selectedTable?.name || ''} disabled={!sourceSchema} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setPreview(null); setConsent(false); setKeyChecks({}); }}>{(tables || []).map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count ?? '未知'} 列{selectedSource?.config?.transformations?.[item.name] ? ' · 已保存整理規則' : ''}）</option>)}</select></label>
        </div>
        {sourceSchema?.tables?.length > 1 && <p className="muted">此來源有 {sourceSchema.tables.length} 張表；請逐張分析並確認。系統會分別保存各表整理規則，建置時可一次選取多張表。</p>}
        {selectedSource && <Notice>{selectedSource.source_type === 'uploaded_file' ? `此來源是上傳檔快照（${selectedSource.config.upload_id}）；新版本需重新上傳及確認，不會自動替換目前版本。` : '確認時會複製目前表格內容，保存成獨立整理資料集；外部來源不會被修改。後續更新需重新執行導入確認。'}</Notice>}
        {sources.loading && <Loading text="載入專案資料來源…" />}{sources.error && <Notice error>{sources.error}</Notice>}{error && !sourceSchema && <Notice error>{error}</Notice>}
      </>}
      {selectedTable?.header_issues && (selectedTable.header_issues.blank_headers.length || selectedTable.header_issues.duplicate_headers.length) ? <Notice error>{`欄名需要先修正：空白欄 ${selectedTable.header_issues.blank_headers.length} 個；重複欄名 ${selectedTable.header_issues.duplicate_headers.join('、') || '無'}`}</Notice> : null}
      <div className="notice" style={{ marginTop: 16 }}>分析會將欄位名稱及資料品質統計送至系統設定的 LLM。樣本值預設不傳送；若開啟下方選項，欄位樣本與候選關係匹配值也會送出。請勿傳送不應提供給該模型服務的敏感資料。
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 12 }}><input type="checkbox" checked={includeSamples} onChange={(event) => setIncludeSamples(event.target.checked)} />允許將少量樣本值提供給 LLM，以協助判讀欄位語意</label>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />我了解欄位名稱與資料品質統計會送至設定的模型服務{includeSamples ? '，且同意傳送少量樣本值' : '，不傳送樣本值'}。</label>
      </div>
      <div className="actions" style={{ marginTop: 16 }}><button className="primary" disabled={!selectedTable || !consent || busy || Boolean(selectedTable?.header_issues?.blank_headers?.length || selectedTable?.header_issues?.duplicate_headers?.length)} onClick={analyze}>{busy ? '分析中…' : '分析資料並提出建議'}</button></div>
    </section>
    <Notice error={error || imports.error || projects.error} />
    {analysis && <>
      <section className="card" style={{ marginTop: 20 }}>
        <div className="row-between"><h2>2. 資料健檢與 AI 建議</h2><Badge tone={analysis.model_used ? 'good' : 'warning'}>{analysis.model_used ? 'LLM 建議' : '規則式建議'}</Badge></div>
        <p>{suggestions?.summary}</p><p className="muted">共 {analysis.profile.total_rows} 列；分析 {analysis.profile.sampled_rows} 列{analysis.profile.sampled ? '（抽樣統計）' : '（完整資料表）'}。{suggestions?.model_note}</p>
        <div className="table-scroll"><table><thead><tr><th>欄位</th><th>型態</th><th>空值</th><th>非空唯一</th><th>主鍵候選與完整檢查</th><th>前後空白</th><th>樣本</th></tr></thead><tbody>{analysis.profile.columns.map((column) => {
          const checkKey = `${sourceMode}:${sourceMode === 'upload' ? uploadId : sourceId}:${selectedTable.name}:${column.name}`;
          const checked = keyChecks[checkKey];
          return <tr key={column.name}><td>{column.name}</td><td>{column.type}</td><td>{column.empty_count}/{column.sample_count}</td><td>{column.unique_non_empty ? '是' : '否'}</td><td>{column.candidate_primary_key ? <><Badge tone={column.primary_key_check_scope === 'full' ? 'good' : 'warning'}>{column.primary_key_check_scope === 'full' ? '全表候選' : '抽樣候選'}</Badge><button style={{ marginLeft: 8 }} disabled={checked?.loading} onClick={() => checkPrimaryKey(column.name)}>{checked?.loading ? '檢查中…' : '完整驗證'}</button>{checked?.valid_primary_key !== undefined && <small style={{ display: 'block' }}>{checked.valid_primary_key ? `全表有效（${checked.total_rows} 列）` : `不通過：空值 ${checked.empty_rows} 列、重複 ${checked.duplicate_key_count} 組`}</small>}{checked?.error && <small style={{ display: 'block', color: '#b42318' }}>{checked.error}</small>}</> : '—'}</td><td>{column.whitespace_values}</td><td>{column.sample_values.join('、') || '—'}</td></tr>;
        })}</tbody></table></div>
        <div className="card-grid" style={{ marginTop: 16 }}><article className="card"><h3>Entity 與正式主鍵</h3>
          <label>資料類型名稱<input value={entityName} onChange={(event) => setEntityName(event.target.value)} placeholder="例如 Employee" maxLength={120} /></label>
          <p className="muted">{suggestions?.entity?.reason}</p><p>{suggestions?.primary_key?.column ? <>AI 建議檢查 <code>{suggestions.primary_key.column}</code></> : '沒有找到可直接採用的單欄主鍵；可選穩定欄位組合，或建立固定快照 ID。'}</p><p className="muted">{suggestions?.primary_key?.reason}</p>
          <label style={{ display: 'flex', gap: 8, marginTop: 12 }}><input type="radio" name="key-strategy" checked={keyStrategy === 'stable'} onChange={() => { setKeyStrategy('stable'); setKeyChecks({}); }} />用穩定識別欄位產生可重現的正式 ID</label>
          {keyStrategy === 'stable' && <><div style={{ margin: '10px 0 4px' }}>{analysis.profile.columns.map((column) => <label key={column.name} style={{ display: 'inline-flex', gap: 6, margin: '4px 12px 4px 0' }}><input type="checkbox" checked={identityColumns.includes(column.name)} onChange={(event) => { setIdentityColumns((current) => event.target.checked ? [...current, column.name] : current.filter((name) => name !== column.name)); setKeyChecks({}); }} />{column.name}</label>)}</div><button disabled={!identityColumns.length || identityCheck?.loading} onClick={() => checkPrimaryKey(identityColumns)}>{identityCheck?.loading ? '全表驗證中…' : identityColumns.length > 1 ? '驗證複合識別鍵' : '驗證識別欄位'}</button>{identityCheck?.valid_primary_key !== undefined && <Notice error={!identityCheck.valid_primary_key}>{identityCheck.valid_primary_key ? `全表驗證通過：${identityCheck.total_rows} 列，無空值與重複。正式 ID 將以「${entityName || 'Entity'}_」加穩定雜湊產生。` : `全表驗證未通過：空值 ${identityCheck.empty_rows} 列、重複 ${identityCheck.duplicate_key_count} 組。請換欄位或改用固定快照。`}</Notice>}{identityCheck?.error && <Notice error>{identityCheck.error}</Notice>}</>}
          <label style={{ display: 'flex', gap: 8, marginTop: 12 }}><input type="radio" name="key-strategy" checked={keyStrategy === 'snapshot'} onChange={() => { setKeyStrategy('snapshot'); setKeyChecks({}); }} />建立並保存固定快照 ID</label>
          {keyStrategy === 'snapshot' && <p className="muted">系統為每列生成 UUID 並保存於整理資料集。這份快照可建置，但新上傳版本不會自動對應舊 ID；需人工確認新版本。</p>}
        </article>
          <article className="card"><h3>欄位整理建議</h3>{suggestions?.cleanup_suggestions?.length ? suggestions.cleanup_suggestions.map((item) => <label key={keyOf(item)} style={{ display: 'flex', gap: 8, marginTop: 8 }}><input type="checkbox" checked={transforms.some((value) => keyOf(value) === keyOf(item))} onChange={() => toggleTransform(item)} />{item.operation === 'trim_whitespace' ? `移除「${item.column}」前後空白` : `將「${item.column}」空白字串轉為空值`}<small className="muted">{item.reason}</small></label>) : <p className="muted">目前沒有明確的格式整理建議。</p>}</article></div>
        <h3 style={{ marginTop: 24 }}>跨表關係候選</h3>{analysis.relation_candidates?.length ? <div className="table-scroll"><table><thead><tr><th>欄位配對</th><th>匹配值數</th><th>來源覆蓋</th><th>目標覆蓋</th><th>目標重複</th><th>AI 建議</th><th>匹配樣本</th></tr></thead><tbody>{analysis.relation_candidates.map((item) => <tr key={item.candidate_id}><td>{item.source_column} → {item.target_table}.{item.target_column}</td><td>{item.matched_distinct_values}</td><td>{Math.round(item.source_coverage * 100)}%</td><td>{Math.round(item.target_coverage * 100)}%</td><td>{Math.round(item.target_duplicate_ratio * 100)}%</td><td>{relationSuggestionIds.has(item.candidate_id) ? '建議檢查' : '—'}</td><td>{item.sample_matches.join('、')}</td></tr>)}</tbody></table></div> : <p className="muted">目前沒有足夠的精確匹配證據。</p>}
        <Notice>候選關係只供參考，不會自動建立 Mapping 或補填外鍵；匹配率以抽樣資料計算。</Notice>
      </section>
      <section className="card" style={{ marginTop: 20 }}><div className="row-between"><h2>3. 預覽整理結果</h2><Badge>唯讀、不回寫</Badge></div><p className="muted">最多顯示 20 列。預覽中的 ID 是示意；按確認後才會建立並保存正式 ID 和整理資料集。</p>
        <div className="actions" style={{ marginBottom: 16 }}><button disabled={busy} onClick={refreshPreview}>{busy ? '更新中…' : '依選取建議更新預覽'}</button></div>
        <div className="card-grid"><PreviewTable title="原始上傳資料" rows={preview?.original_rows || analysis.preview.original_rows} /><PreviewTable title="整理後（預覽）" rows={preview?.rows || analysis.preview.rows} /></div><Notice>{preview?.notice || analysis.notice}</Notice>
        <div className="notice" style={{ marginTop: 18 }}><strong>確認後會建立專案整理資料集。</strong> 建置頁可選用該資料集，再設定 Mapping。{sourceMode === 'upload' ? '原始上傳檔會保留，整理副本會保存至專案資料區。' : selectedSource?.source_type === 'uploaded_file' ? '這是上傳檔快照；新版本需要重新上傳並確認。' : '外部來源不會被修改，系統會保存確認當下讀取到的資料副本。'}
        </div>
        <div className="actions" style={{ marginTop: 16 }}>
          <button className="primary" disabled={registering || busy || !entityName.trim() || (keyStrategy === 'stable' && !identityCheck?.valid_primary_key)} onClick={registerSource}>{registering ? '建立整理資料集…' : '確認並保存整理資料集'}</button>
          <Link className="button" to={`/projects/${encodeURIComponent(projectId)}/build?tab=configure`}>前往建置資料</Link>
        </div>
        {registeredSource && <Notice>已建立整理資料集「{registeredSource.source.name}」，保存 {registeredSource.dataset.row_count} 列；主鍵策略：{registeredSource.dataset.key_strategy === 'snapshot' ? '固定快照 UUID' : `穩定識別欄位（${registeredSource.dataset.identity_columns.join(' + ')}）`}。正式 ID 範例：{registeredSource.dataset.platform_id_samples?.join('、') || '無資料列'}。可到建置資料頁選取它，使用 <code>platform_id</code> 設定 Mapping。</Notice>}
      </section>
    </>}
  </main>;
}
