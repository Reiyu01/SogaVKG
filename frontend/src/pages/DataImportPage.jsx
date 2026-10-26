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
    <PageHeader eyebrow="DATA IMPORT" title="資料導入" description="檢查資料、確認主鍵，保存整理後的資料集。" actions={<a className="button" href="/docs/DATA_IMPORT_TUTORIAL.md" target="_blank" rel="noreferrer">導入教學</a>} />
    <nav aria-label="資料導入步驟" className="card" style={{ display: 'flex', gap: 24, marginBottom: 20, padding: '14px 20px' }}>
      {[['1', '選擇來源'], ['2', '檢查與預覽'], ['3', '保存資料集']].map(([number, label], index) => {
        const active = index === 0 ? !analysis : index === 1 ? Boolean(analysis) && !registeredSource : Boolean(registeredSource);
        return <div key={number} style={{ color: active ? '#185fa5' : '#667085', fontWeight: active ? 700 : 500 }}><span style={{ display: 'inline-grid', placeItems: 'center', width: 24, height: 24, borderRadius: '50%', marginRight: 8, background: active ? '#e6f1fb' : '#f2f4f7' }}>{number}</span>{label}</div>;
      })}
    </nav>
    <section className="card">
      <h2>選擇資料來源</h2>
      <div className="form-grid">
        <label>專案<select value={projectId} onChange={(event) => { setUploadId(''); setSourceId(''); setSourceSchema(null); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null); setParams({ project_id: event.target.value }); }}>
          {(projects.data?.projects || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>資料來源類型<select value={sourceMode} onChange={(event) => { const next = event.target.value; setSourceMode(next); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null); setSourceSchema(null); if (next === 'source' && sourceId) loadSavedSource(sourceId); }}><option value="upload">上傳新檔案</option><option value="source">使用已設定來源</option></select></label>
      </div>
      {sourceMode === 'upload' ? <>
      <label style={{ display: 'block', marginTop: 16 }}>選擇表格檔案<input type="file" accept=".csv,.tsv,.xlsx,text/csv,text/tab-separated-values,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(event) => { setFile(event.target.files?.[0] || null); setConsent(false); setAnalysis(null); setPreview(null); }} /></label>
      <div className="actions"><button className="primary" disabled={!file || busy} onClick={uploadFile}>{busy ? '處理中…' : '上傳至專案'}</button></div>
      {imports.loading ? <Loading text="載入檔案…" /> : imports.data?.imports?.length ? <details style={{ marginTop: 16 }}><summary>已上傳檔案（{imports.data.imports.length}）</summary><div className="table-scroll" style={{ marginTop: 12 }}><table><thead><tr><th>檔案</th><th>工作表</th><th>版本</th><th>操作</th></tr></thead><tbody>{imports.data.imports.map((item) => <tr key={item.id}><td>{item.name}</td><td>{item.tables?.map((table) => table.name).join('、') || '—'}</td><td>v{item.revision || 1}</td><td><button disabled={busy} onClick={() => deleteUpload(item)}>刪除</button></td></tr>)}</tbody></table></div></details> : null}
      {imports.data?.imports?.length ? <div className="form-grid" style={{ marginTop: 16 }}>
        <label>暫存檔案<select value={uploadId} onChange={(event) => { setUploadId(event.target.value); setAnalysis(null); setPreview(null); setConsent(false); setRegisteredSource(null); }}>
          {imports.data.imports.map((item) => <option value={item.id} key={item.id}>{item.name} · v{item.revision || 1}{item.source_id ? ' · 已加入來源' : ''}</option>)}
        </select></label>
        <label>工作表／資料表<select value={selectedTable?.name || ''} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setPreview(null); setConsent(false); setKeyChecks({}); }}>
          {tables.map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count} 列{upload?.registered_tables?.includes(item.name) ? ' · 已保存整理規則' : ''}）</option>)}
        </select></label>
      </div> : null}
      {sourceMode === 'upload' && tables.length > 1 && <p className="muted">此檔案有 {tables.length} 張工作表，可逐張導入。</p>}
      </> : <>
        <div className="form-grid" style={{ marginTop: 16 }}>
        <label>專案資料來源<select value={sourceId} onChange={(event) => loadSavedSource(event.target.value)}><option value="">選擇一個已啟用來源</option>{(sources.data?.sources || []).filter((item) => item.active && item.source_type !== 'prepared_dataset').map((item) => <option key={item.id} value={item.id}>{item.name}（{item.source_type === 'uploaded_file' ? '系統上傳檔' : item.source_type}）</option>)}</select></label>
          <label>資料表／工作表<select value={selectedTable?.name || ''} disabled={!sourceSchema} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setPreview(null); setConsent(false); setKeyChecks({}); }}>{(tables || []).map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count ?? '未知'} 列{selectedSource?.config?.transformations?.[item.name] ? ' · 已保存整理規則' : ''}）</option>)}</select></label>
        </div>
        {sourceSchema?.tables?.length > 1 && <p className="muted">此來源有 {sourceSchema.tables.length} 張表，可逐張導入。</p>}
        {sources.loading && <Loading text="載入專案資料來源…" />}{sources.error && <Notice error>{sources.error}</Notice>}{error && !sourceSchema && <Notice error>{error}</Notice>}
      </>}
      {selectedTable?.header_issues && (selectedTable.header_issues.blank_headers.length || selectedTable.header_issues.duplicate_headers.length) ? <Notice error>{`欄名需要先修正：空白欄 ${selectedTable.header_issues.blank_headers.length} 個；重複欄名 ${selectedTable.header_issues.duplicate_headers.join('、') || '無'}`}</Notice> : null}
      <div className="notice" style={{ marginTop: 16 }}>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8 }}><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />同意將欄位名稱與品質統計送至 AI 分析</label>
        <label style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8 }}><input type="checkbox" checked={includeSamples} onChange={(event) => setIncludeSamples(event.target.checked)} />同時提供少量樣本值</label>
      </div>
      <div className="actions" style={{ marginTop: 16 }}><button className="primary" disabled={!selectedTable || !consent || busy || Boolean(selectedTable?.header_issues?.blank_headers?.length || selectedTable?.header_issues?.duplicate_headers?.length)} onClick={analyze}>{busy ? '分析中…' : '檢查資料'}</button></div>
    </section>
    <Notice error={error || imports.error || projects.error} />
    {analysis && <>
      <section className="card" style={{ marginTop: 20 }}>
        <div className="row-between"><h2>資料檢查</h2><Badge tone={analysis.model_used ? 'good' : 'warning'}>{analysis.model_used ? 'AI 建議' : '自動建議'}</Badge></div>
        <p className="muted">{analysis.profile.total_rows} 列 · 分析 {analysis.profile.sampled_rows} 列{analysis.profile.sampled ? '（抽樣）' : ''}</p>
        <div className="card-grid" style={{ marginBottom: 16 }}><article className="card"><h3>資料類型與主鍵</h3>
          <label>資料類型<input value={entityName} onChange={(event) => setEntityName(event.target.value)} placeholder="例如 Employee" maxLength={120} /></label>
          <p className="muted">{suggestions?.primary_key?.column ? `建議識別欄位：${suggestions.primary_key.column}` : '請選擇可穩定識別資料的欄位，或使用快照 ID。'}</p>
          <label style={{ display: 'flex', gap: 8, marginTop: 10 }}><input type="radio" name="key-strategy" checked={keyStrategy === 'stable'} onChange={() => { setKeyStrategy('stable'); setKeyChecks({}); }} />穩定識別欄位</label>
          {keyStrategy === 'stable' && <><div style={{ margin: '8px 0' }}>{analysis.profile.columns.map((column) => <label key={column.name} style={{ display: 'inline-flex', gap: 6, margin: '4px 12px 4px 0' }}><input type="checkbox" checked={identityColumns.includes(column.name)} onChange={(event) => { setIdentityColumns((current) => event.target.checked ? [...current, column.name] : current.filter((name) => name !== column.name)); setKeyChecks({}); }} />{column.name}</label>)}</div><button disabled={!identityColumns.length || identityCheck?.loading} onClick={() => checkPrimaryKey(identityColumns)}>{identityCheck?.loading ? '驗證中…' : '全表驗證'}</button>{identityCheck?.valid_primary_key !== undefined && <small style={{ display: 'block', marginTop: 8 }}>{identityCheck.valid_primary_key ? `通過 · ${identityCheck.total_rows} 列` : `未通過 · 空值 ${identityCheck.empty_rows} 列 · 重複 ${identityCheck.duplicate_key_count} 組`}</small>}{identityCheck?.error && <small style={{ display: 'block', color: '#b42318' }}>{identityCheck.error}</small>}</>}
          <label style={{ display: 'flex', gap: 8, marginTop: 10 }}><input type="radio" name="key-strategy" checked={keyStrategy === 'snapshot'} onChange={() => { setKeyStrategy('snapshot'); setKeyChecks({}); }} />固定快照 ID</label>
        </article>
        <article className="card"><h3>欄位整理</h3>{suggestions?.cleanup_suggestions?.length ? suggestions.cleanup_suggestions.map((item) => <label key={keyOf(item)} style={{ display: 'flex', gap: 8, marginTop: 8 }}><input type="checkbox" checked={transforms.some((value) => keyOf(value) === keyOf(item))} onChange={() => toggleTransform(item)} />{item.operation === 'trim_whitespace' ? `移除「${item.column}」前後空白` : `將「${item.column}」空白字串轉為空值`}</label>) : <p className="muted">無建議</p>}</article></div>
        <h3>欄位品質</h3>
        <div className="table-scroll"><table><thead><tr><th>欄位</th><th>型態</th><th>空值</th><th>非空唯一</th><th>主鍵驗證</th></tr></thead><tbody>{analysis.profile.columns.map((column) => {
          const checkKey = `${sourceMode}:${sourceMode === 'upload' ? uploadId : sourceId}:${selectedTable.name}:${column.name}`;
          const checked = keyChecks[checkKey];
          return <tr key={column.name}><td>{column.name}</td><td>{column.type}</td><td>{column.empty_count}/{column.sample_count}</td><td>{column.unique_non_empty ? '是' : '否'}</td><td>{column.candidate_primary_key ? <><Badge tone={column.primary_key_check_scope === 'full' ? 'good' : 'warning'}>{column.primary_key_check_scope === 'full' ? '候選' : '抽樣候選'}</Badge><button style={{ marginLeft: 8 }} disabled={checked?.loading} onClick={() => checkPrimaryKey(column.name)}>{checked?.loading ? '驗證中…' : '驗證'}</button>{checked?.valid_primary_key !== undefined && <small style={{ display: 'block' }}>{checked.valid_primary_key ? `通過 · ${checked.total_rows} 列` : `未通過 · 空值 ${checked.empty_rows} · 重複 ${checked.duplicate_key_count}`}</small>}{checked?.error && <small style={{ display: 'block', color: '#b42318' }}>{checked.error}</small>}</> : '—'}</td></tr>;
        })}</tbody></table></div>
        {analysis.relation_candidates?.length > 0 && <details style={{ marginTop: 18 }}><summary>關係候選（{analysis.relation_candidates.length}）</summary><div className="table-scroll" style={{ marginTop: 12 }}><table><thead><tr><th>欄位配對</th><th>匹配值</th><th>來源覆蓋</th><th>目標覆蓋</th><th>AI</th></tr></thead><tbody>{analysis.relation_candidates.map((item) => <tr key={item.candidate_id}><td>{item.source_column} → {item.target_table}.{item.target_column}</td><td>{item.matched_distinct_values}</td><td>{Math.round(item.source_coverage * 100)}%</td><td>{Math.round(item.target_coverage * 100)}%</td><td>{relationSuggestionIds.has(item.candidate_id) ? '建議' : '—'}</td></tr>)}</tbody></table></div></details>}
      </section>
      <section className="card" style={{ marginTop: 20 }}><div className="row-between"><h2>預覽與保存</h2><Badge>唯讀預覽</Badge></div>
        <div className="actions" style={{ marginBottom: 16 }}><button disabled={busy} onClick={refreshPreview}>{busy ? '更新中…' : '依選取建議更新預覽'}</button></div>
        <div className="card-grid"><PreviewTable title="來源" rows={preview?.original_rows || analysis.preview.original_rows} /><PreviewTable title="整理後" rows={preview?.rows || analysis.preview.rows} /></div>
        <div className="actions" style={{ marginTop: 16 }}>
          <button className="primary" disabled={registering || busy || !entityName.trim() || (keyStrategy === 'stable' && !identityCheck?.valid_primary_key)} onClick={registerSource}>{registering ? '建立整理資料集…' : '確認並保存整理資料集'}</button>
        </div>
        {registeredSource && <div className="notice" style={{ marginTop: 16 }}><strong>資料集已保存</strong> · {registeredSource.dataset.row_count} 列 · {registeredSource.dataset.key_strategy === 'snapshot' ? '固定快照 ID' : `穩定識別欄位：${registeredSource.dataset.identity_columns.join(' + ')}`}<p style={{ margin: '8px 0' }}>主鍵範例：{registeredSource.dataset.platform_id_samples?.slice(0, 2).join('、') || '無資料列'}</p><Link className="button primary" to={`/projects/${encodeURIComponent(projectId)}/build?tab=configure`}>前往建立 Mapping</Link></div>}
      </section>
    </>}
  </main>;
}
