import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, PageHeader } from '../ui';
import { request, useResource } from '../api';

const display = (value) => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const sqlIdentifier = (value) => `"${String(value || '').replaceAll('"', '""')}"`;
function PreviewTable({ title, rows, originalRows = [], highlightChanges = false, illustrativeColumns = [] }) {
  const columns = [...new Set((rows || []).flatMap((row) => Object.keys(row)))];
  const originalColumns = new Set(Object.keys(originalRows[0] || {}));
  const addedColumns = new Set(columns.filter((column) => !originalColumns.has(column)));
  return <section className="data-import-preview"><h3>{title}</h3>{rows?.length ? <div className="table-scroll"><table><thead><tr>{columns.map((column) => <th className={addedColumns.has(column) ? 'data-import-added' : ''} key={column}>{column}{addedColumns.has(column) && <span className="data-import-change-tag">新增</span>}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{columns.map((column) => {
    const added = addedColumns.has(column);
    const changed = highlightChanges && !added && originalRows[index] && String(originalRows[index][column] ?? '') !== String(row[column] ?? '');
    const illustrative = added && illustrativeColumns.includes(column);
    return <td className={added ? 'data-import-added' : changed ? 'data-import-modified' : ''} key={column}>{illustrative ? <span className="data-import-example-value">UUID（示意）</span> : display(row[column])}</td>;
  })}</tr>)}</tbody></table></div> : <p className="muted">沒有可預覽的資料列。</p>}</section>;
}

export default function DataImportPage() {
  const navigate = useNavigate();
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
  const [files, setFiles] = useState([]);
  const [batchSelections, setBatchSelections] = useState([]);
  const [batchResults, setBatchResults] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [consent, setConsent] = useState(false);
  const [analysis, setAnalysis] = useState(null);
  const [batchUsedAi, setBatchUsedAi] = useState(false);
  const [sourceVerified, setSourceVerified] = useState(false);
  const [verificationMessage, setVerificationMessage] = useState('');
  const [includeSamples, setIncludeSamples] = useState(false);
  const [registering, setRegistering] = useState(false);
  const upload = (imports.data?.imports || []).find((item) => item.id === uploadId);
  const selectedSource = (sources.data?.sources || []).find((item) => item.id === sourceId);
  const tables = sourceMode === 'upload' ? upload?.tables || [] : sourceSchema?.tables || [];
  const selectedTable = tables.find((item) => item.name === tableName) || tables[0];
  const suggestions = analysis?.suggestions;
  const keyColumn = suggestions?.primary_key?.suggested_column_name || suggestions?.primary_key?.column || 'record_id';
  const guideSourceType = analysis ? (analysis.source?.source_type === 'uploaded_file' ? 'spreadsheet' : analysis.source?.source_type) : (sourceMode === 'upload' ? 'spreadsheet' : selectedSource?.source_type);
  const analysisTableName = analysis?.profile?.table || selectedTable?.name || '';
  const databaseTable = sqlIdentifier(analysisTableName);
  const databaseKey = sqlIdentifier(keyColumn);
  const sourceEditGuide = guideSourceType === 'google_sheets' ? {
    title: 'Google Sheets',
    body: '在試算表最左側新增主鍵欄。可用 Apps Script 一次為既有資料產生 UUID；執行一次後保留欄位值，後續同步不要重跑產生流程。',
    code: `function addStableIdColumn() {\n  const sheet = SpreadsheetApp.getActiveSheet();\n  const lastRow = sheet.getLastRow();\n  sheet.insertColumnBefore(1);\n  sheet.getRange(1, 1).setValue("${keyColumn}");\n  if (lastRow > 1) {\n    const values = Array.from({ length: lastRow - 1 }, () => [Utilities.getUuid()]);\n    sheet.getRange(2, 1, values.length, 1).setValues(values);\n  }\n}`,
  } : guideSourceType === 'postgresql' ? {
    title: 'PostgreSQL',
    body: '先確認資料表目前沒有另一個 Primary Key。若已有主鍵，不要直接替換，需先確認外鍵及既有 Mapping 依賴；可以保留現有主鍵，並替新欄位加 UNIQUE。資料庫欄位的實體順序不影響 Mapping，預覽會把新欄顯示在最前面。',
    code: `ALTER TABLE ${databaseTable}\n  ADD COLUMN ${databaseKey} UUID NOT NULL DEFAULT gen_random_uuid();\n\n-- 僅在資料表目前沒有 Primary Key 時執行\nALTER TABLE ${databaseTable}\n  ADD CONSTRAINT ${sqlIdentifier(`${analysisTableName || 'table'}_pkey`)} PRIMARY KEY (${databaseKey});\n\n-- 若已有其他 Primary Key，保留它，改用此唯一約束\nALTER TABLE ${databaseTable}\n  ADD CONSTRAINT ${sqlIdentifier(`${analysisTableName || 'table'}_${keyColumn}_unique`)} UNIQUE (${databaseKey});`,
  } : guideSourceType === 'sqlite' ? {
    title: 'SQLite',
    body: '新增欄位後為既有資料各產生一次 UUID，接著建立唯一索引。不要在每次同步時重新產生 ID。',
    code: `ALTER TABLE ${databaseTable} ADD COLUMN ${databaseKey} TEXT;\n\nUPDATE ${databaseTable}\nSET ${databaseKey} = lower(hex(randomblob(4)) || '-' || hex(randomblob(2)) || '-' || hex(randomblob(2)) || '-' || hex(randomblob(2)) || '-' || hex(randomblob(6)))\nWHERE ${databaseKey} IS NULL;\n\nCREATE UNIQUE INDEX ${sqlIdentifier(`${analysisTableName || 'table'}_${keyColumn}_unique`)}\nON ${databaseTable} (${databaseKey});`,
  } : {
    title: 'Excel／CSV／TSV',
    body: `在表格最左側插入一欄並命名為「${keyColumn}」。為每筆既有資料產生一個 UUID，然後貼上為純文字／值；不要保留會重新計算的隨機公式。`,
  };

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
    if (!files.length || !projectId || busy) return;
    setBusy(true); setError(''); setSourceVerified(false); setVerificationMessage('');
    try {
      let firstResult = null;
      for (const file of files) {
        const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/imports`, {
          method: 'POST', body: file,
          headers: { 'Content-Type': file.type || 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
        });
        firstResult ||= result;
      }
      if (firstResult) { setUploadId(firstResult.id); setTableName(firstResult.tables?.[0]?.name || ''); }
      setFiles([]); setConsent(false); imports.reload();
    } catch (e) { setError(e.message); imports.reload(); }
    finally { setBusy(false); }
  }

  function addSelectedTable() {
    if (!selectedTable || !projectId) return;
    if (selectedTable.header_issues?.blank_headers?.length || selectedTable.header_issues?.duplicate_headers?.length) {
      setError('請先修正欄名空白或重複的資料表，再加入批次。');
      return;
    }
    const kind = sourceMode === 'upload' ? 'upload' : 'source';
    const id = kind === 'upload' ? uploadId : sourceId;
    if (!id) return;
    const item = { kind, id, table: selectedTable.name, sourceName: kind === 'upload' ? upload?.name : selectedSource?.name };
    const key = `${kind}:${id}:${item.table}`;
    setBatchSelections((current) => current.some((entry) => entry.ref === key) ? current : [...current, { ...item, ref: key }]);
    setBatchResults([]); setAnalysis(null); setBatchUsedAi(false); setSourceVerified(false);
    setError('');
  }

  function selectBatchResult(result) {
    setAnalysis(result);
    setSourceVerified(result.suggestions?.primary_key?.action === 'keep_existing');
    setVerificationMessage('');
  }

  async function analyze() {
    if (!projectId || !batchSelections.length || !consent || busy) return;
    setBusy(true); setError(''); setAnalysis(null); setSourceVerified(false); setVerificationMessage('');
    try {
      const payload = {
        include_samples: includeSamples,
        tables: batchSelections.map(({ kind, id, table }) => ({ kind, table, ...(kind === 'upload' ? { upload_id: id } : { source_id: id }) })),
      };
      const batch = await request(`/builder/projects/${encodeURIComponent(projectId)}/data-preflight/batch`, { method: 'POST', body: JSON.stringify(payload) });
      const results = (batch.results || []).map((result) => {
        const selected = batchSelections.find((item) => item.ref === result.ref);
        const identityColumn = result.suggestions?.primary_key?.suggested_column_name;
        const originalRows = (result.preview?.original_rows || []).map(({ _preview_platform_id, ...row }) => row);
        const shouldPreviewIdentity = Boolean(result.suggestions?.primary_key?.generate_platform_id && identityColumn && !originalRows.some((row) => Object.hasOwn(row, identityColumn)));
        const previewRows = (result.preview?.rows || []).map(({ _preview_platform_id, ...row }) => shouldPreviewIdentity ? { [identityColumn]: 'UUID（示意）', ...row } : row);
        return {
          ...result,
          source_snapshot: { mode: selected.kind, sourceId: selected.kind === 'source' ? selected.id : '', uploadId: selected.kind === 'upload' ? selected.id : '', tableName: selected.table },
          preview: { ...result.preview, original_rows: originalRows, rows: previewRows, illustrative_columns: shouldPreviewIdentity ? [identityColumn] : [] },
        };
      });
      setBatchResults(results);
      if (results[0]) selectBatchResult(results[0]);
      setBatchUsedAi(Boolean(batch.model_used));
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function loadSavedSource(id) {
    setSourceId(id); setSourceSchema(null); setSourceVerified(false); setVerificationMessage(''); setConsent(false);
    if (!id) return;
    setBusy(true); setError('');
    try {
      const result = await request(`/builder/sources/${encodeURIComponent(id)}/schema?project_id=${encodeURIComponent(projectId)}`, { method: 'POST' });
      setSourceSchema(result); setTableName(result.tables?.[0]?.name || '');
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function verifyUpdatedSource() {
    if (!analysis || !keyColumn || busy) return;
    setBusy(true); setError(''); setVerificationMessage(''); setSourceVerified(false);
    try {
      let columns = [];
      const analysisTable = analysis.source_snapshot?.tableName;
      if (analysis.source_snapshot?.mode === 'upload') {
        if (uploadId === analysis.source_snapshot.uploadId) {
          setVerificationMessage('請先上傳修改後的新檔案，再重新讀取欄位。');
          return;
        }
        const latestImports = await request(importsPath);
        const latestUpload = (latestImports.imports || []).find((item) => item.id === uploadId);
        const latestTable = latestUpload?.tables?.find((item) => item.name === analysisTable);
        columns = latestTable?.columns || [];
        imports.reload();
      } else {
        const checkedSourceId = analysis.source_snapshot?.sourceId;
        const latestSchema = await request(`/builder/sources/${encodeURIComponent(checkedSourceId)}/schema?project_id=${encodeURIComponent(projectId)}`, { method: 'POST' });
        setSourceSchema(latestSchema);
        columns = latestSchema.tables?.find((item) => item.name === analysisTable)?.columns?.map((column) => typeof column === 'string' ? column : column.name) || [];
      }
      if (columns.includes(keyColumn)) {
        setSourceVerified(true);
        if (analysis.source_snapshot?.mode === 'upload') {
          setAnalysis((current) => current ? { ...current, source_snapshot: { ...current.source_snapshot, verifiedUploadId: uploadId } } : current);
        }
        setVerificationMessage(`已從來源重新讀取「${analysisTable}」，確認欄位「${keyColumn}」存在。`);
      } else {
        setVerificationMessage(`目前讀取到的「${analysisTable}」仍沒有「${keyColumn}」欄位。請確認修改並重新匯入／同步後再檢查。`);
      }
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function deleteUpload(item) {
    if (!window.confirm(`刪除暫存檔「${item.name}」第 ${item.revision || 1} 版？這會刪除系統保存的原始檔。`)) return;
    setBusy(true); setError('');
    try {
      await request(`/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
      imports.reload();
      if (item.id === uploadId) { setUploadId(''); setAnalysis(null); }
      setBatchSelections((current) => current.filter((entry) => !(entry.kind === 'upload' && entry.id === item.id)));
      setBatchResults([]); setAnalysis(null);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function continueToMapping() {
    if (!analysis || !sourceVerified || registering) return;
    setRegistering(true); setError('');
    try {
      const targetTable = analysis.source_snapshot?.tableName;
      const targetUploadId = analysis.source_snapshot?.verifiedUploadId || analysis.source_snapshot?.uploadId;
      let source = selectedSource;
      if (analysis.source_snapshot?.mode === 'upload') {
        source = (sources.data?.sources || []).find((item) => item.source_type === 'uploaded_file' && item.config?.upload_id === targetUploadId && item.config?.table_name === targetTable);
        if (!source) {
          source = await request('/builder/sources', { method: 'POST', body: JSON.stringify({
            project_id: projectId,
            name: `${analysis.source?.name || '上傳資料'} · ${targetTable}`,
            source_type: 'uploaded_file',
            config: { upload_id: targetUploadId, table_name: targetTable },
          }) });
        }
      } else {
        source = (sources.data?.sources || []).find((item) => item.id === analysis.source_snapshot?.sourceId);
      }
      if (!source?.id) throw new Error('找不到可用的資料來源，請重新選擇來源或上傳檔案。');
      navigate(`/projects/${encodeURIComponent(projectId)}/build?tab=configure&source_id=${encodeURIComponent(source.id)}`);
    } catch (e) { setError(e.message); }
    finally { setRegistering(false); }
  }

  if (projects.loading) return <main className="page"><Loading /></main>;
  if (projects.error) return <main className="page"><PageHeader eyebrow="資料整理" title="資料導入" description="選擇專案後，可上傳表格或使用已設定的來源。" /><Notice error={projects.error} onRetry={projects.reload} /></main>;
  if (!projectId) return <main className="page"><PageHeader eyebrow="Data import" title="資料導入" description="先上傳表格，再檢查資料並預覽 AI 建議。" /><Empty title="目前沒有可使用的專案">請先建立專案或請管理者將你加入專案。</Empty></main>;

  return <main className="page data-import-page">
    <PageHeader eyebrow="Data import" title="資料導入" description="和 AI 一起整理資料，查看建議修改前後的差異。" actions={<Link className="button" to="/guide/docs/data-import">操作教學</Link>} />
    <section className="card">
      <h2>選擇資料來源</h2>
      <div className="form-grid">
        <label>專案<select value={projectId} onChange={(event) => { setUploadId(''); setSourceId(''); setSourceSchema(null); setAnalysis(null); setBatchResults([]); setBatchSelections([]); setConsent(false); setParams({ project_id: event.target.value }); }}>
          {(projects.data?.projects || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}
        </select></label>
        <label>目前加入的資料<select value={sourceMode} onChange={(event) => { const next = event.target.value; setSourceMode(next); setConsent(false); setSourceSchema(null); if (next === 'source' && sourceId) loadSavedSource(sourceId); }}><option value="upload">上傳檔案／選工作表</option><option value="source">已設定來源／選資料表</option></select></label>
      </div>
      {sourceMode === 'upload' ? <>
      <label style={{ display: 'block', marginTop: 16 }}>選擇一個或多個表格檔案<input type="file" multiple accept=".csv,.tsv,.xlsx,text/csv,text/tab-separated-values,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(event) => { setFiles(Array.from(event.target.files || [])); event.target.value = ''; setConsent(false); setSourceVerified(false); setVerificationMessage(''); }} /></label>
      {files.length > 0 && <small>待上傳：{files.map((item) => item.name).join('、')}</small>}
      <div className="actions"><button className="primary" disabled={!files.length || busy} onClick={uploadFile}>{busy ? '處理中…' : `上傳 ${files.length || ''} 個檔案至專案`}</button></div>
      {imports.loading ? <Loading text="載入檔案…" /> : imports.data?.imports?.length ? <details style={{ marginTop: 16 }}><summary>已上傳檔案（{imports.data.imports.length}）</summary><div className="table-scroll" style={{ marginTop: 12 }}><table><thead><tr><th>檔案</th><th>工作表</th><th>版本</th><th>操作</th></tr></thead><tbody>{imports.data.imports.map((item) => <tr key={item.id}><td>{item.name}</td><td>{item.tables?.map((table) => table.name).join('、') || '—'}</td><td>v{item.revision || 1}</td><td><button disabled={busy} onClick={() => deleteUpload(item)}>刪除</button></td></tr>)}</tbody></table></div></details> : null}
      {imports.data?.imports?.length ? <div className="form-grid" style={{ marginTop: 16 }}>
        <label>暫存檔案<select value={uploadId} onChange={(event) => { setUploadId(event.target.value); setSourceVerified(false); setVerificationMessage(''); setConsent(false); }}>
          {imports.data.imports.map((item) => <option value={item.id} key={item.id}>{item.name} · v{item.revision || 1}{item.source_id ? ' · 已加入來源' : ''}</option>)}
        </select></label>
        <label>工作表／資料表<select value={selectedTable?.name || ''} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setConsent(false); }}>
          {tables.map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count} 列{upload?.registered_tables?.includes(item.name) ? ' · 已保存整理規則' : ''}）</option>)}
        </select></label>
      </div> : null}
      {sourceMode === 'upload' && tables.length > 1 && <p className="muted">此檔案有 {tables.length} 張工作表，可逐張導入。</p>}
      </> : <>
        <div className="form-grid" style={{ marginTop: 16 }}>
        <label>專案資料來源<select value={sourceId} onChange={(event) => loadSavedSource(event.target.value)}><option value="">選擇一個已啟用來源</option>{(sources.data?.sources || []).filter((item) => item.active && item.source_type !== 'prepared_dataset').map((item) => <option key={item.id} value={item.id}>{item.name}（{item.source_type === 'uploaded_file' ? '系統上傳檔' : item.source_type}）</option>)}</select></label>
          <label>資料表／工作表<select value={selectedTable?.name || ''} disabled={!sourceSchema} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setConsent(false); }}>{(tables || []).map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count ?? '未知'} 列{selectedSource?.config?.transformations?.[item.name] ? ' · 已保存整理規則' : ''}）</option>)}</select></label>
        </div>
        {sourceSchema?.tables?.length > 1 && <p className="muted">此來源有 {sourceSchema.tables.length} 張表，可逐張導入。</p>}
        {sources.loading && <Loading text="載入專案資料來源…" />}{sources.error && <Notice error={sources.error} onRetry={sources.reload} />}{error && !sourceSchema && <Notice error>{error}</Notice>}
      </>}
      <div className="actions" style={{ marginTop: 16 }}><button type="button" disabled={!selectedTable || busy || batchSelections.length >= 20 || (sourceMode === 'upload' ? !uploadId : !sourceId)} onClick={addSelectedTable}>加入本次分析</button></div>
      {batchSelections.length > 0 && <section className="data-import-batch" aria-label="本次分析資料表">
        <div className="row-between"><div><h3>本次分析</h3><p>已選 {batchSelections.length} / 20 張表。LLM 會比較這些表格，並參照專案既有 Mapping。</p></div><button type="button" onClick={() => { setBatchSelections([]); setBatchResults([]); setAnalysis(null); }}>清空</button></div>
        <ul>{batchSelections.map((item) => <li key={item.ref}><span><strong>{item.table}</strong><small>{item.sourceName} · {item.kind === 'upload' ? '上傳檔案' : '已設定來源'}</small></span><button type="button" aria-label={`移除 ${item.table}`} onClick={() => { setBatchSelections((current) => current.filter((entry) => entry.ref !== item.ref)); setBatchResults([]); setAnalysis(null); }}>移除</button></li>)}</ul>
      </section>}
      {selectedTable?.header_issues && (selectedTable.header_issues.blank_headers.length || selectedTable.header_issues.duplicate_headers.length) ? <Notice error>{`欄名需要先修正：空白欄 ${selectedTable.header_issues.blank_headers.length} 個；重複欄名 ${selectedTable.header_issues.duplicate_headers.join('、') || '無'}`}</Notice> : null}
      <div className="data-import-consent"><label><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />同意將欄位名稱與資料統計送至 AI 分析</label><details><summary>樣本資料隱私設定</summary><label><input type="checkbox" checked={includeSamples} onChange={(event) => setIncludeSamples(event.target.checked)} />另外提供少量樣本值，讓 AI 更了解欄位內容</label></details></div>
      <div className="actions" style={{ marginTop: 16 }}><button className="primary" disabled={!batchSelections.length || !consent || busy} onClick={analyze}>{busy ? '分析中…' : `分析 ${batchSelections.length} 張表`}</button></div>
    </section>
    <Notice error={error || imports.error} onRetry={imports.error ? imports.reload : undefined} />
    {analysis && <section className="data-import-result" aria-label="AI 資料整理結果">
      {batchResults.length > 1 && <nav className="data-import-result-tabs" aria-label="分析結果資料表">{batchResults.map((result) => <button type="button" key={result.ref} className={analysis.ref === result.ref ? 'active' : ''} aria-current={analysis.ref === result.ref ? 'page' : undefined} onClick={() => selectBatchResult(result)}>{result.profile.table}<small>{result.source.name}</small></button>)}</nav>}
      <div className="data-import-chat">
        <div className="data-import-avatar" aria-hidden="true">AI</div>
        <div className="data-import-message">
          <div className="data-import-speaker">資料整理助手</div>
          <p>{suggestions?.summary || `我看過「${analysisTableName}」的欄位與資料，以下列出有依據的建議。`}</p>
          {suggestions?.user_instructions?.map((item, index) => <p key={`${item.step}-${index}`}><strong>{item.step}：</strong>{item.action}{item.reason ? ` ${item.reason}` : ''}</p>)}
          {suggestions?.relation_suggestions?.map((item) => {
            const candidate = analysis.relation_candidates?.find((entry) => entry.candidate_id === item.candidate_id);
            if (!candidate) return null;
            return <p key={item.candidate_id}><strong>待確認關聯：</strong><code>{analysisTableName}.{candidate.source_column}</code> → <code>{candidate.target_entity || candidate.target_table}.{candidate.target_column}</code>。{item.reason || `樣本值涵蓋率：${Math.round(candidate.source_coverage * 100)}%。請確認語意後再到 Mapping 設定。`}</p>;
          })}
          {suggestions?.primary_key?.generate_platform_id && <details className="data-import-source-guide"><summary>查看 {sourceEditGuide.title} 的修改方式</summary><p>{sourceEditGuide.body}</p>{sourceEditGuide.code && <pre><code>{sourceEditGuide.code}</code></pre>}</details>}
          {suggestions?.cleanup_suggestions?.length > 0 && <p><strong>這次預覽的整理：</strong>{suggestions.cleanup_suggestions.filter((item) => item.apply_by_default).map((item) => item.operation === 'trim_whitespace' ? `移除「${item.column}」前後空白` : `將「${item.column}」空白字串轉成空值`).join('；') || '沒有欄位清理操作'}。下方右側可查看結果。</p>}
          {suggestions?.primary_key?.action === 'keep_existing' && !suggestions?.user_instructions?.length && !suggestions?.relation_suggestions?.length && !suggestions?.cleanup_suggestions?.length && <p className="muted">目前沒有其他必須修改的項目。</p>}
          <p className="data-import-meta">{analysis.source.name} · 分析 {analysis.profile.sampled_rows} / {analysis.profile.total_rows ?? '未知'} 列{analysis.profile.sampled ? '（抽樣）' : ''} · {batchUsedAi ? '由 AI 產生建議' : '目前使用自動建議'}</p>
        </div>
      </div>
      <div className="data-import-preview-heading"><div><h2>修改前後預覽</h2><p>左側是目前資料，右側是套用建議後的預覽。</p></div></div>
      <div className="data-import-preview-grid"><PreviewTable title="修改前" rows={analysis.preview.original_rows} /><PreviewTable title="修改後" rows={analysis.preview.rows} originalRows={analysis.preview.original_rows} highlightChanges illustrativeColumns={analysis.preview.illustrative_columns} /></div>
      {suggestions?.primary_key?.generate_platform_id && <p className="data-import-footnote">新增欄位中的 UUID 是預覽示意值；正式修改時，請在來源表為每筆資料產生並保存唯一值。這裡不會寫入或修改來源。</p>}
      <div className="data-import-next"><div><strong>{sourceVerified ? '來源主鍵已確認' : '先修改來源再繼續'}</strong><span>{suggestions?.primary_key?.action === 'keep_existing' ? `將沿用「${keyColumn}」作為主鍵，可直接前往 Mapping。` : analysis.source_snapshot?.mode === 'upload' ? `請先重新上傳修改後的檔案（目前建議欄位：${keyColumn}），再檢查新檔案。` : `在來源新增「${keyColumn}」並填入穩定值後，重新讀取來源欄位。`}</span>{verificationMessage && <span role="status">{verificationMessage}</span>}</div><div className="actions"><button disabled={busy || registering} onClick={verifyUpdatedSource}>{busy ? '讀取中…' : '重新讀取並確認欄位'}</button><button className="primary" disabled={!sourceVerified || registering || busy} onClick={continueToMapping}>{registering ? '準備來源…' : '前往 Mapping 建置'}</button></div></div>
    </section>}
  </main>;
}
