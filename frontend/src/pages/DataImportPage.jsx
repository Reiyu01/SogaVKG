import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Loading, Notice, PageHeader } from '../ui';
import { request, useResource } from '../api';
import { confirmDialog } from '../feedback';

const display = (value) => value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value);
const sqlIdentifier = (value) => `"${String(value || '').replaceAll('"', '""')}"`;
function identityReferenceValues(column, examples, count) {
  const supplied = Array.isArray(examples) ? examples.map((value) => String(value || '').trim()).filter(Boolean) : [];
  const values = [...new Set(supplied)];
  const last = values.at(-1) || '';
  const numbered = last.match(/^(.*?)(\d+)$/);
  const stem = String(column || 'record').replace(/(?:[_\s-]?(?:uuid|id|key|code|number|no))$/i, '').replace(/[^a-z\d]+/gi, '_').replace(/^_+|_+$/g, '').toLowerCase() || 'record';
  while (values.length < count) {
    const nextNumber = numbered ? Number(numbered[2]) + (values.length - supplied.length + 1) : values.length + 1;
    const generated = numbered
      ? `${numbered[1]}${String(nextNumber).padStart(numbered[2].length, '0')}`
      : `${stem}_${String(nextNumber).padStart(3, '0')}`;
    values.push(generated);
  }
  return values.slice(0, count);
}

function PreviewTable({ title, rows, originalRows = [], highlightChanges = false, illustrativeColumns = [], reorderedColumns = [] }) {
  const columns = [...new Set((rows || []).flatMap((row) => Object.keys(row)))];
  const originalColumns = new Set(Object.keys(originalRows[0] || {}));
  const addedColumns = new Set(highlightChanges ? columns.filter((column) => !originalColumns.has(column)) : []);
  const movedColumns = new Set(highlightChanges ? reorderedColumns : []);
  return <section className="data-import-preview"><h3>{title}</h3>{rows?.length ? <div className="table-scroll"><table><thead><tr>{columns.map((column) => <th className={addedColumns.has(column) ? 'data-import-added' : movedColumns.has(column) ? 'data-import-reordered' : ''} key={column}>{column}{addedColumns.has(column) && <span className="data-import-change-tag">新增</span>}{movedColumns.has(column) && <span className="data-import-order-tag">建議置前</span>}</th>)}</tr></thead><tbody>{rows.map((row, index) => <tr key={index}>{columns.map((column) => {
    const added = addedColumns.has(column);
    const changed = highlightChanges && !added && originalRows[index] && String(originalRows[index][column] ?? '') !== String(row[column] ?? '');
    const illustrative = added && illustrativeColumns.includes(column);
    return <td className={added ? 'data-import-added' : changed ? 'data-import-modified' : ''} key={column}>{illustrative ? <span className="data-import-example-value" title="格式參考，並非實際寫入來源的值">參考：{display(row[column])}</span> : display(row[column])}</td>;
  })}</tr>)}</tbody></table></div> : <p className="muted">沒有可預覽的資料列。</p>}</section>;
}

export default function DataImportPage() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const projects = useResource('/builder/projects');
  const editableProjects = (projects.data?.projects || []).filter((item) => item.can_edit !== false);
  const workspaceMode = params.get('workspace') === '1' || (!projects.loading && !projects.error && !editableProjects.length);
  const projectId = workspaceMode ? '' : editableProjects.some((item) => item.id === params.get('project_id')) ? params.get('project_id') : editableProjects[0]?.id || '';
  const importsPath = workspaceMode ? '/resource-library/imports' : projectId ? `/builder/projects/${encodeURIComponent(projectId)}/imports` : '';
  const imports = useResource(importsPath);
  const [workspaceSourceProjectId, setWorkspaceSourceProjectId] = useState('');
  const [workspaceSourceScope, setWorkspaceSourceScope] = useState('user');
  const sourceCollectionProjectId = workspaceMode ? (workspaceSourceScope === 'project' ? workspaceSourceProjectId : '') : projectId;
  const sources = useResource(sourceCollectionProjectId ? `/builder/sources?project_id=${encodeURIComponent(sourceCollectionProjectId)}` : '/resource-library/sources');
  const personalSources = useResource('/resource-library/sources');
  const reusableResources = useResource('/resource-library');
  const relationMappings = useResource(!workspaceMode && projectId ? `/builder/mappings?project_id=${encodeURIComponent(projectId)}` : '');
  const [relationSelection, setRelationSelection] = useState({ projectId: '', entities: [] });
  const additionalRelationEntities = relationSelection.projectId === projectId ? relationSelection.entities : [];
  const [relationTableFilter, setRelationTableFilter] = useState('');
  const relationTables = (relationMappings.data?.mappings || []).filter((item) => item.ingestion?.source_id);
  const visibleRelationTables = relationTables.filter((item) => [
    item.label, item.entity, item.ingestion?.source_table || item.source?.table,
  ].some((value) => value?.toLowerCase().includes(relationTableFilter.trim().toLowerCase())));
  const [relationDiscovery, setRelationDiscovery] = useState(null);
  const [uploadId, setUploadId] = useState(params.get('upload_id') || '');
  const [sourceMode, setSourceMode] = useState('upload');
  const [sourceId, setSourceId] = useState('');
  const [resourceId, setResourceId] = useState('');
  const [sourceSchema, setSourceSchema] = useState(null);
  const [tableName, setTableName] = useState('');
  const [files, setFiles] = useState([]);
  const [filesDragging, setFilesDragging] = useState(false);
  const [batchSelections, setBatchSelections] = useState([]);
  const [batchResults, setBatchResults] = useState([]);
  const [verifiedBatchRefs, setVerifiedBatchRefs] = useState([]);
  const [confirmedRelations, setConfirmedRelations] = useState({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [consent, setConsent] = useState(false);
  const [analysis, setAnalysis] = useState(null);
  const [batchUsedAi, setBatchUsedAi] = useState(false);
  const [sourceVerified, setSourceVerified] = useState(false);
  const [verificationMessage, setVerificationMessage] = useState('');
  const [registering, setRegistering] = useState(false);
  const [workspaceResourceName, setWorkspaceResourceName] = useState('');
  const [workspaceVisibility, setWorkspaceVisibility] = useState('private');
  const [sourceForm, setSourceForm] = useState({ source_type: 'postgresql', name: '', host: '', port: '5432', database: '', username: '', password: '', path: '', spreadsheet_id: '', service_account_json: '' });
  const [apiResources, setApiResources] = useState([{ name: 'records', path: '/v1/records', records_path: '', pagination_type: 'auto', page_size: '50', max_pages: '100', offset_param: 'offset', limit_param: 'limit', page_param: 'page', page_size_param: 'page_size', cursor_param: 'cursor', cursor_path: 'next_cursor', pagination_overrides_text: '{}', params_text: '{}', filter_params_text: '{}', api_parameters: [], lookup: null }]);
  const [apiPaginationAdvanced, setApiPaginationAdvanced] = useState('{}');
  const [openApiOperations, setOpenApiOperations] = useState([]);
  const [selectedOpenApiOperation, setSelectedOpenApiOperation] = useState('');
  const upload = (imports.data?.imports || []).find((item) => item.id === uploadId);
  const selectedResource = (reusableResources.data?.resources || []).find((item) => item.id === resourceId);
  const selectedSource = (workspaceMode && workspaceSourceScope === 'user' ? personalSources.data?.sources || [] : sources.data?.sources || []).find((item) => item.id === sourceId);
  const sourceOptions = workspaceMode && workspaceSourceScope === 'project' && !workspaceSourceProjectId ? [] : workspaceMode && workspaceSourceScope === 'user' ? personalSources.data?.sources || [] : sources.data?.sources || [];
  const tables = sourceMode === 'upload' ? upload?.tables || [] : sourceMode === 'source' ? sourceSchema?.tables || [] : [];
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

  function setImportTarget(value) {
    setRelationSelection({ projectId: '', entities: [] }); setRelationTableFilter(''); setRelationDiscovery(null);
    setUploadId(''); setSourceId(''); setResourceId(''); setSourceSchema(null); setAnalysis(null); setBatchResults([]); setBatchSelections([]); setConsent(false);
    if (value === 'workspace') setSourceForm((current) => ({ ...current, source_type: current.source_type === 'sqlite' ? 'postgresql' : current.source_type }));
    setParams(value === 'workspace' ? { workspace: '1' } : { project_id: value }, { replace: true });
  }

  useEffect(() => {
    if (workspaceMode) return;
    if (!projects.loading && projectId && params.get('project_id') !== projectId) setParams({ project_id: projectId }, { replace: true });
  }, [projects.loading, projectId, params, setParams, workspaceMode]);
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
    if (!workspaceMode && projectId && uploadId) setParams({ project_id: projectId, upload_id: uploadId }, { replace: true });
  }, [projectId, uploadId, setParams, workspaceMode]);

  async function uploadFile() {
    if (!files.length || (!workspaceMode && !projectId) || busy) return;
    setBusy(true); setError(''); setSourceVerified(false); setVerificationMessage('');
    try {
      const uploaded = [];
      for (const file of files) {
        const result = await request(workspaceMode ? '/resource-library/imports' : `/builder/projects/${encodeURIComponent(projectId)}/imports`, {
          method: 'POST', body: file,
          headers: { 'Content-Type': file.type || 'application/octet-stream', 'X-Filename': encodeURIComponent(file.name) },
        });
        uploaded.push(result);
      }
      const selectedProjectId = workspaceMode ? '' : projectId;
      const additions = uploaded.flatMap((file) => (file.tables || []).map((table) => ({
        kind: 'upload', id: file.id, projectId: selectedProjectId,
        sourceScope: 'project', table: table.name, sourceName: file.name,
        headerIssues: table.header_issues,
        ref: `upload:${selectedProjectId}:${file.id}:${table.name}`,
      })));
      const invalid = additions.filter((item) => item.headerIssues?.blank_headers?.length || item.headerIssues?.duplicate_headers?.length);
      const valid = additions.filter((item) => !item.headerIssues?.blank_headers?.length && !item.headerIssues?.duplicate_headers?.length);
      const existing = new Set(batchSelections.map((item) => item.ref));
      const unique = valid.filter((item) => !existing.has(item.ref));
      const available = Math.max(0, 20 - batchSelections.length);
      const omitted = Math.max(0, unique.length - available);
      setBatchSelections([...batchSelections, ...unique.slice(0, available)]);
      const firstResult = uploaded[0];
      if (firstResult) { setUploadId(firstResult.id); setTableName(firstResult.tables?.[0]?.name || ''); }
      setBatchResults([]); setAnalysis(null); setBatchUsedAi(false); setVerifiedBatchRefs([]); setConfirmedRelations({});
      setFiles([]); setConsent(false); imports.reload();
      const notes = [];
      if (invalid.length) notes.push(`${invalid.length} 張工作表因欄名空白或重複，未加入清單`);
      if (omitted) notes.push(`${omitted} 張表超過每批 20 張上限，未加入清單`);
      setVerificationMessage(`已上傳 ${uploaded.length} 個檔案，加入 ${valid.length - omitted} 張資料表至本次清單${notes.length ? `；${notes.join('；')}` : ''}。`);
    } catch (e) { setError(e.message); imports.reload(); }
    finally { setBusy(false); }
  }

  function selectFiles(fileList) {
    setFiles(Array.from(fileList || []));
    setConsent(false);
    setSourceVerified(false);
    setVerificationMessage('');
  }

  async function importOpenApiSpec(file) {
    if (!file) return;
    setBusy(true); setError('');
    try {
      const specText = await file.text();
      const result = await request('/builder/source/http-json/openapi-preview', { method: 'POST', body: JSON.stringify({ project_id: projectId || undefined, spec_text: specText }) });
      setOpenApiOperations(result.operations || []);
      setSelectedOpenApiOperation('');
      setVerificationMessage(`已讀取「${result.title}」，找到 ${(result.operations || []).filter((item) => item.can_list !== false).length} 個可匯入的資料端點，並檢查可用的單筆查詢路徑。`);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  function addOpenApiOperation() {
    const operation = openApiOperations.find((item) => item.path === selectedOpenApiOperation);
    if (!operation) return;
    const tail = operation.path.split('/').filter(Boolean).pop() || 'records';
    const name = (operation.operation_id || tail).replace(/[^\p{L}\p{N}_-]+/gu, '_').slice(0, 80) || `resource_${apiResources.length + 1}`;
    const itemOperation = openApiOperations.find((candidate) => candidate.can_list === false
      && candidate.path.replace(/\/\{[^/]+\}$/, '') === operation.path
      && (candidate.path_parameters || []).length === 1);
    const itemParameter = itemOperation?.path_parameters?.[0]?.name;
    const apiParameters = [...(operation.query_parameters || []), ...(itemOperation?.path_parameters || [])]
      .map(({ name: parameterName, in: location }) => ({ name: parameterName, in: location }));
    setApiResources((current) => [...current, {
      name, path: operation.path, records_path: '', pagination_type: 'auto', page_size: '50', max_pages: '100',
      offset_param: 'offset', limit_param: 'limit', page_param: 'page', page_size_param: 'page_size',
      cursor_param: 'cursor', cursor_path: 'next_cursor', pagination_overrides_text: '{}', params_text: '{}',
      filter_params_text: '{}', api_parameters,
      ...(itemOperation && itemParameter ? { lookup: { path: itemOperation.path, parameter: itemParameter, column: itemParameter } } : {}),
    }]);
    setSelectedOpenApiOperation('');
  }

  async function saveImportSource(event) {
    event.preventDefault(); setBusy(true); setError('');
    try {
      const config = sourceForm.source_type === 'postgresql'
        ? { host: sourceForm.host.trim(), port: Number(sourceForm.port || 5432), database: sourceForm.database.trim(), username: sourceForm.username.trim(), password: sourceForm.password }
        : sourceForm.source_type === 'sqlite'
          ? { path: sourceForm.path.trim() }
          : sourceForm.source_type === 'google_sheets'
            ? { spreadsheet_id: sourceForm.spreadsheet_id.trim(), service_account_json: sourceForm.service_account_json }
            : {
              base_url: sourceForm.base_url.trim(), auth_type: sourceForm.auth_type || 'none', api_key_header: sourceForm.api_key_header || 'X-API-Key',
              api_credential: sourceForm.auth_type === 'bearer' ? { token: sourceForm.api_token } : sourceForm.auth_type === 'api_key' ? { api_key: sourceForm.api_token } : sourceForm.auth_type === 'basic' ? { username: sourceForm.api_username, password: sourceForm.api_password } : undefined,
              resources: apiResources.map((resource) => ({ name: resource.name.trim(), path: resource.path.trim(), records_path: resource.records_path.trim(), pagination: { type: resource.pagination_type, page_size: Number(resource.page_size || 50), max_pages: Number(resource.max_pages || 100), offset_param: resource.offset_param, limit_param: resource.limit_param, page_param: resource.page_param, page_size_param: resource.page_size_param, cursor_param: resource.cursor_param, cursor_path: resource.cursor_path, ...JSON.parse(resource.pagination_overrides_text || '{}'), ...JSON.parse(apiPaginationAdvanced || '{}') }, params: JSON.parse(resource.params_text || '{}'), filter_params: JSON.parse(resource.filter_params_text || '{}'), api_parameters: resource.api_parameters || [], ...(resource.lookup ? { lookup: resource.lookup } : {}) })),
            };
      let saved;
      if (workspaceMode) {
        saved = await request('/resource-library/sources', { method: 'POST', body: JSON.stringify({ name: sourceForm.name.trim(), source_type: sourceForm.source_type, config }) });
        personalSources.reload();
        setSourceId(saved.id);
        const schema = await request(`/resource-library/sources/${encodeURIComponent(saved.id)}/schema`, { method: 'POST' });
        setSourceSchema(schema); setTableName(schema.tables?.[0]?.name || '');
      } else {
        const schema = await request('/builder/source/schema', { method: 'POST', body: JSON.stringify({ project_id: projectId, source_type: sourceForm.source_type, config }) });
        saved = await request('/builder/sources', { method: 'POST', body: JSON.stringify({ project_id: projectId, name: sourceForm.name.trim(), source_type: sourceForm.source_type, config }) });
        sources.reload(); setSourceId(saved.id); setSourceSchema(schema); setTableName(schema.tables?.[0]?.name || '');
      }
      setSourceForm((current) => ({ ...current, name: saved.name, password: '', path: '', service_account_json: '', api_token: '', api_username: '', api_password: '' }));
      setSourceVerified(false); setConsent(false); setAnalysis(null); setBatchResults([]);
      setVerificationMessage(`連線成功，已保存「${saved.name}」並載入資料表。`);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function applySavedResource() {
    if (!selectedResource || !projectId || registering || busy) return;
    setRegistering(true); setError('');
    try {
      const result = await request(`/resource-library/${encodeURIComponent(selectedResource.id)}/apply/${encodeURIComponent(projectId)}`, { method: 'POST' });
      if (result.status === 'sources_required') {
        const missing = result.sources.map((source) => `${source.name}（${source.source_type}）`).join('、');
        setError(`套用前需要先在目標專案建立對應來源：${missing}`);
        return;
      }
      if (result.status === 'mapping_conflicts') {
        if (!(await confirmDialog({ title: '要覆蓋同名的資料類型嗎？', message: `專案裡已經有：${result.conflicts.join('、')}。覆蓋後會改用資源庫中的設定。`, confirmLabel: '覆蓋', danger: true }))) return;
        await request(`/resource-library/${encodeURIComponent(selectedResource.id)}/apply/${encodeURIComponent(projectId)}?replace_existing=true`, { method: 'POST' });
      }
      setVerificationMessage(`已將「${selectedResource.name}」的 Mapping 套用到專案。`);
    } catch (e) { setError(e.message); }
    finally { setRegistering(false); }
  }

  function addSelectedTable() {
    if (!selectedTable || (!workspaceMode && !projectId)) return;
    if (selectedTable.header_issues?.blank_headers?.length || selectedTable.header_issues?.duplicate_headers?.length) {
      setError('請先修正欄名空白或重複的資料表，再加入批次。');
      return;
    }
    const kind = sourceMode === 'upload' ? 'upload' : 'source';
    const id = kind === 'upload' ? uploadId : sourceId;
    if (!id) return;
    const item = { kind, id, projectId: workspaceMode ? (kind === 'source' && workspaceSourceScope === 'project' ? workspaceSourceProjectId : '') : projectId, sourceScope: kind === 'source' && workspaceMode ? workspaceSourceScope : 'project', table: selectedTable.name, sourceName: kind === 'upload' ? upload?.name : selectedSource?.name };
    const key = `${kind}:${item.projectId || ''}:${id}:${item.table}`;
    setBatchSelections((current) => current.some((entry) => entry.ref === key) ? current : [...current, { ...item, ref: key }]);
    setBatchResults([]); setAnalysis(null); setBatchUsedAi(false); setSourceVerified(false);
    setError('');
  }

  function selectBatchResult(result) {
    setAnalysis(result);
    const verified = result.suggestions?.primary_key?.action === 'keep_existing' || verifiedBatchRefs.includes(result.ref);
    setSourceVerified(verified);
    setVerificationMessage('');
  }

  async function analyze() {
    if ((!workspaceMode && !projectId) || !batchSelections.length || !consent || busy) return;
    setBusy(true); setError(''); setAnalysis(null); setRelationDiscovery(null); setSourceVerified(false); setVerificationMessage('');
    try {
      const payload = {
        include_samples: true,
        ...(!workspaceMode ? { additional_relation_entities: additionalRelationEntities } : {}),
        tables: batchSelections.map(({ kind, id, projectId: selectedProjectId, sourceScope, table }) => workspaceMode ? { kind, table, ...(kind === 'upload' ? { upload_id: id } : { source_id: id, source_scope: sourceScope, ...(sourceScope === 'project' ? { project_id: selectedProjectId } : {}) }) } : { kind, table, ...(kind === 'upload' ? { upload_id: id } : { source_id: id }) }),
      };
      const batch = await request(workspaceMode ? '/resource-library/data-preflight/batch' : `/builder/projects/${encodeURIComponent(projectId)}/data-preflight/batch`, { method: 'POST', body: JSON.stringify(payload) });
      const results = (batch.results || []).map((result) => {
        const selected = batchSelections.find((item) => item.kind === result.source?.kind && item.id === result.source?.id && item.table === result.profile?.table);
        if (!selected) throw new Error(`無法對應分析結果「${result.profile?.table || ''}」到本次選取的來源。`);
        const identityColumn = result.suggestions?.primary_key?.suggested_column_name;
        const primaryKey = result.suggestions?.primary_key || {};
        const originalRows = (result.preview?.original_rows || []).map(({ _preview_platform_id, ...row }) => row);
        const shouldPreviewIdentity = Boolean(result.suggestions?.primary_key?.generate_platform_id && identityColumn && !originalRows.some((row) => Object.hasOwn(row, identityColumn)));
        const exampleValues = shouldPreviewIdentity ? identityReferenceValues(identityColumn, primaryKey.example_values, (result.preview?.rows || []).length) : [];
        const previewRows = (result.preview?.rows || []).map(({ _preview_platform_id, ...row }, index) => {
          const withSuggestedIdentity = shouldPreviewIdentity ? { [identityColumn]: exampleValues[index], ...row } : row;
          const moveExistingKey = !shouldPreviewIdentity && primaryKey.move_to_first && primaryKey.column && Object.hasOwn(withSuggestedIdentity, primaryKey.column);
          if (!moveExistingKey) return withSuggestedIdentity;
          return { [primaryKey.column]: withSuggestedIdentity[primaryKey.column], ...Object.fromEntries(Object.entries(withSuggestedIdentity).filter(([column]) => column !== primaryKey.column)) };
        });
        const movedKeyColumn = !shouldPreviewIdentity && primaryKey.move_to_first && primaryKey.column && originalRows[0] && Object.keys(originalRows[0]).indexOf(primaryKey.column) > 0 ? [primaryKey.column] : [];
        return {
          ...result,
          source_snapshot: { mode: selected.kind, sourceId: selected.kind === 'source' ? selected.id : '', sourceScope: selected.sourceScope, projectId: selected.projectId || '', uploadId: selected.kind === 'upload' ? selected.id : '', tableName: selected.table },
          preview: { ...result.preview, original_rows: originalRows, rows: previewRows, illustrative_columns: shouldPreviewIdentity ? [identityColumn] : [], reordered_columns: movedKeyColumn },
        };
      });
      setBatchResults(results);
      setConfirmedRelations({});
      setVerifiedBatchRefs(results.filter((item) => item.suggestions?.primary_key?.action === 'keep_existing').map((item) => item.ref));
      if (results[0]) selectBatchResult(results[0]);
      setBatchUsedAi(Boolean(batch.model_used));
      setRelationDiscovery(batch.relation_discovery || null);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function loadSavedSource(id) {
    setSourceId(id); setSourceSchema(null); setSourceVerified(false); setVerificationMessage(''); setConsent(false);
    if (!id) return;
    if (workspaceMode && workspaceSourceScope === 'project' && !workspaceSourceProjectId) return;
    setBusy(true); setError('');
    try {
      const sourceProjectId = workspaceMode ? workspaceSourceProjectId : projectId;
      const result = workspaceMode && workspaceSourceScope === 'user'
        ? await request(`/resource-library/sources/${encodeURIComponent(id)}/schema`, { method: 'POST' })
        : await request(`/builder/sources/${encodeURIComponent(id)}/schema?project_id=${encodeURIComponent(sourceProjectId)}`, { method: 'POST' });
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
        const sourceSchemaPath = workspaceMode && analysis.source_snapshot?.sourceScope === 'user'
          ? `/resource-library/sources/${encodeURIComponent(checkedSourceId)}/schema`
          : `/builder/sources/${encodeURIComponent(checkedSourceId)}/schema?project_id=${encodeURIComponent(analysis.source_snapshot?.projectId || workspaceSourceProjectId || projectId)}`;
        const latestSchema = await request(sourceSchemaPath, { method: 'POST' });
        setSourceSchema(latestSchema);
        columns = latestSchema.tables?.find((item) => item.name === analysisTable)?.columns?.map((column) => typeof column === 'string' ? column : column.name) || [];
      }
      if (columns.includes(keyColumn)) {
        const mode = analysis.source_snapshot?.mode;
        const tableRequest = mode === 'upload'
          ? { kind: 'upload', upload_id: uploadId, table: analysisTable }
          : { kind: 'source', source_id: analysis.source_snapshot?.sourceId, ...(workspaceMode ? { source_scope: analysis.source_snapshot?.sourceScope, ...(analysis.source_snapshot?.sourceScope === 'project' ? { project_id: analysis.source_snapshot?.projectId } : {}) } : {}), table: analysisTable };
        const refreshed = await request(workspaceMode ? '/resource-library/data-preflight/batch' : `/builder/projects/${encodeURIComponent(projectId)}/data-preflight/batch`, {
          method: 'POST', body: JSON.stringify({ include_samples: true, tables: [tableRequest],
            ...(!workspaceMode ? { additional_relation_entities: additionalRelationEntities } : {}),
          }),
        });
        const freshResult = refreshed.results?.[0];
        if (!freshResult) throw new Error('重新預覽沒有回傳資料表結果。');
        const freshRef = freshResult.ref;
        const nextResult = { ...freshResult, source_snapshot: { mode, sourceId: mode === 'source' ? analysis.source_snapshot.sourceId : '', sourceScope: analysis.source_snapshot?.sourceScope, projectId: analysis.source_snapshot?.projectId || '', uploadId: mode === 'upload' ? uploadId : '', verifiedUploadId: mode === 'upload' ? uploadId : undefined, tableName: analysisTable } };
        setBatchResults((current) => current.map((item) => item.ref === analysis.ref ? nextResult : item));
        // Relation candidate IDs can change after a fresh preview. Never carry
        // confirmations from the old sample into the newly generated plan.
        setConfirmedRelations({});
        setAnalysis(nextResult);
        const primaryKeyConfirmed = freshResult.suggestions?.primary_key?.action === 'keep_existing';
        setSourceVerified(primaryKeyConfirmed);
        setVerifiedBatchRefs((current) => [...current.filter((ref) => ref !== analysis.ref && ref !== freshRef), ...(primaryKeyConfirmed ? [freshRef] : [])]);
        setBatchUsedAi(Boolean(refreshed.model_used));
        setVerificationMessage(primaryKeyConfirmed
          ? `已重新讀取並檢查「${analysisTable}」；「${freshResult.suggestions.primary_key.column}」通過完整性檢查，右側預覽已更新。`
          : `已重新讀取「${analysisTable}」，但主鍵尚未通過完整檢查；請依最新建議處理後再確認。`);
      } else {
        setVerificationMessage(`目前讀取到的「${analysisTable}」仍沒有「${keyColumn}」欄位。請確認修改並重新匯入／同步後再檢查。`);
      }
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function deleteUpload(item) {
    if (!(await confirmDialog({ title: `刪除「${item.name}」第 ${item.revision || 1} 版？`, message: '系統保存的原始檔會一併刪除，無法復原。', confirmLabel: '刪除檔案', danger: true }))) return;
    setBusy(true); setError('');
    try {
      await request(workspaceMode ? `/resource-library/imports/${encodeURIComponent(item.id)}` : `/builder/projects/${encodeURIComponent(projectId)}/imports/${encodeURIComponent(item.id)}`, { method: 'DELETE' });
      imports.reload();
      if (item.id === uploadId) { setUploadId(''); setAnalysis(null); }
      setBatchSelections((current) => current.filter((entry) => !(entry.kind === 'upload' && entry.id === item.id)));
      setBatchResults([]); setAnalysis(null);
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function continueToMapping() {
    if (!analysis || !sourceVerified || registering) return;
    if (batchResults.length === 1) return continueBatchToMapping();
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

  async function continueBatchToMapping() {
    if (!batchResults.length || batchResults.some((item) => !verifiedBatchRefs.includes(item.ref)) || registering) return;
    setRegistering(true); setError('');
    try {
      const prepared = [];
      for (const item of batchResults) {
        const snapshot = item.source_snapshot || {};
        const uploadIdForTable = snapshot.verifiedUploadId || snapshot.uploadId;
        let source = snapshot.mode === 'source'
          ? (sources.data?.sources || []).find((candidate) => candidate.id === snapshot.sourceId)
          : (sources.data?.sources || []).find((candidate) => candidate.source_type === 'uploaded_file' && candidate.config?.upload_id === uploadIdForTable && candidate.config?.table_name === snapshot.tableName);
        if (!source && snapshot.mode === 'upload') source = await request('/builder/sources', { method: 'POST', body: JSON.stringify({
          project_id: projectId, name: `${item.source?.name || '上傳資料'} · ${snapshot.tableName}`,
          source_type: 'uploaded_file', config: { upload_id: uploadIdForTable, table_name: snapshot.tableName },
        }) });
        if (!source?.id) throw new Error(`無法準備來源「${item.source?.name || ''}」的資料表「${snapshot.tableName}」。`);
        prepared.push({ ...item, sourceId: source.id, sourceProfile: source });
      }
      const generatedEntities = prepared.map((item) => {
        const sourceTable = item.source_snapshot.tableName;
        const sourceType = item.source?.source_type || (item.source_snapshot.mode === 'upload' ? 'uploaded_file' : '');
        const key = item.suggestions?.primary_key?.suggested_column_name || item.suggestions?.primary_key?.column || item.profile.primary_key_candidate || item.profile.columns?.find((column) => column.primary_key)?.name || 'id';
        const entity = sourceTable.replace(/[_\-\s]+(.)?/g, (_, char) => char ? char.toUpperCase() : '').replace(/^(.)/, (char) => char.toUpperCase());
        const fieldMappings = item.suggestions?.mapping?.field_mappings || [];
        const propertyByColumn = new Map(fieldMappings.map((field) => [field.source_column, field]));
        return { entity, label: item.suggestions?.entity?.label || sourceTable, description: item.suggestions?.entity?.description || '', sourceType, sourceId: item.sourceId, sourceTable, nodeLabel: entity, displayProperty: item.suggestions?.mapping?.display_property || '', primaryKey: key,
          properties: (item.profile.columns || []).map((column) => {
            const field = propertyByColumn.get(column.name);
            return { column: column.name, property: field?.name || column.name, label: field?.label || column.name, type: field?.type || (/int|real|num|decimal|float|double/i.test(column.type || '') ? 'number' : /bool/i.test(column.type || '') ? 'boolean' : 'string'), searchable: field?.searchable ?? true, vocabularyIndex: field?.vocabulary_index_enabled ?? field?.vocabulary_index_suggested ?? false, primaryKey: column.name === key };
          }), relations: [], _batchRef: item.ref };
      });
      const entityBySourceTable = new Map(generatedEntities.map((entity) => [`${entity.sourceId}::${entity.sourceTable}`, entity.entity]));
      // Use the exact canonical candidate shown in the unified relation list.
      // Previously confirmation was stored per table/candidate and then
      // reconstructed from each table's raw candidates; when the list
      // canonicalized duplicate directions, that second lookup could miss it.
      for (const entry of relationChoices.filter((choice) => confirmedRelations[choice.groupKey])) {
        const candidate = entry.candidate;
        const sourceItem = prepared.find((item) => item.ref === entry.resultRef);
        const sourceEntity = generatedEntities.find((entity) => entity._batchRef === entry.resultRef);
        if (!sourceItem || !sourceEntity) continue;
        const target = prepared.find((item) => item.source?.id === candidate.target_source_id && item.profile.table === candidate.target_table);
        const targetEntity = target
          ? generatedEntities.find((entity) => entity._batchRef === target.ref)?.entity
          : entityBySourceTable.get(`${candidate.target_source_id}::${candidate.target_table}`) || candidate.target_entity;
        if (!targetEntity || !candidate.source_column || !candidate.target_column) continue;
        const relation = {
          name: `${candidate.source_column}_to_${targetEntity}`.replace(/[^A-Za-z0-9_]/g, '_'),
          label: `${candidate.target_table}`,
          relationshipType: `RELATED_TO_${targetEntity.toUpperCase().replace(/[^A-Z0-9]+/g, '_')}`,
          foreignKey: candidate.source_column,
          targetEntity,
          targetKey: candidate.target_column,
          displayProperty: '',
        };
        if (!sourceEntity.relations.some((item) => item.foreignKey === relation.foreignKey && item.targetEntity === relation.targetEntity && item.targetKey === relation.targetKey)) {
          sourceEntity.relations.push(relation);
        }
      }
      generatedEntities.forEach((entity) => { delete entity._batchRef; });
      const selectedTables = generatedEntities.map((entity) => `${entity.sourceId}::${entity.sourceTable}`);
      const first = generatedEntities[0];
      const batchBuildSources = new Map();
      for (const item of prepared) {
        const sourceIdForItem = item.sourceId;
        const sourceType = item.source?.source_type || (item.source_snapshot.mode === 'upload' ? 'uploaded_file' : '');
        const sourceName = item.sourceProfile?.name || item.source?.name || item.source_snapshot.tableName;
        if (!batchBuildSources.has(sourceIdForItem)) {
          batchBuildSources.set(sourceIdForItem, { id: sourceIdForItem, name: sourceName, type: sourceType, status: 'ready', schema: { source_type: sourceType, tables: [] } });
        }
        const profile = item.profile || {};
        batchBuildSources.get(sourceIdForItem).schema.tables.push({
          name: item.source_snapshot.tableName,
          row_count: profile.total_rows,
          columns: (profile.columns || []).map((column) => ({
            name: column.name, type: column.type, nullable: column.nullable,
            primary_key: Boolean(column.source_primary_key || column.primary_key || profile.primary_key_assessment?.column === column.name),
          })),
          foreign_keys: profile.declared_foreign_keys || [],
        });
      }
      const buildSourcesForDraft = [...batchBuildSources.values()];
      window.sessionStorage.setItem(`sogavkg:builder-draft:${projectId}`, JSON.stringify({ origin: 'data_import_batch', projectId, step: 2, knowledgeName: '批次匯入資料模型', sourceType: first.sourceType, sourceId: first.sourceId, schema: buildSourcesForDraft[0]?.schema || null, buildSources: buildSourcesForDraft, selectedTables, entities: generatedEntities, selectedTemplateId: '' }));
      navigate(`/projects/${encodeURIComponent(projectId)}/build?tab=configure`);
    } catch (e) { setError(e.message); }
    finally { setRegistering(false); }
  }

  function updateVocabularySelection(ref, sourceColumn, enabled) {
    const update = (item) => item.ref !== ref ? item : {
      ...item,
      suggestions: {
        ...item.suggestions,
        mapping: {
          ...item.suggestions?.mapping,
          field_mappings: (item.suggestions?.mapping?.field_mappings || []).map((field) => field.source_column === sourceColumn
            ? { ...field, vocabulary_index_enabled: enabled }
            : field),
        },
      },
    };
    setBatchResults((current) => current.map(update));
    setAnalysis((current) => current?.ref === ref ? update(current) : current);
  }

  const relationCandidatesForBatch = batchResults.flatMap((result) => (result.suggestions?.relation_suggestions || []).flatMap((suggestion) => {
    const candidate = result.relation_candidates?.find((entry) => entry.candidate_id === suggestion.candidate_id);
    if (!candidate) return [];
    let sourceResult = result;
    let canonicalCandidate = candidate;
    if (!candidate.target_column_is_primary_key) {
      const reverse = batchResults.flatMap((other) => (other.relation_candidates || []).map((entry) => ({ result: other, candidate: entry }))).find(({ result: other, candidate: entry }) =>
        other.source?.id === candidate.target_source_id && other.profile?.table === candidate.target_table
        && entry.target_source_id === result.source?.id && entry.target_table === result.profile?.table
        && entry.source_column === candidate.target_column && entry.target_column === candidate.source_column
        && entry.target_column_is_primary_key
      );
      if (reverse) { sourceResult = reverse.result; canonicalCandidate = reverse.candidate; }
    }
    const sourceColumn = sourceResult.profile?.columns?.find((column) => column.name === canonicalCandidate.source_column);
    return [{
      resultRef: sourceResult.ref, candidate: canonicalCandidate, suggestion,
      sourceTable: sourceResult.profile?.table || canonicalCandidate.source_entity_hint,
      sourceIsPrimaryKey: Boolean(sourceColumn?.source_primary_key || sourceColumn?.primary_key || sourceResult.suggestions?.primary_key?.column === canonicalCandidate.source_column),
      groupKey: [
        `${sourceResult.source?.id || ''}:${sourceResult.profile?.table || ''}.${canonicalCandidate.source_column}`,
        `${canonicalCandidate.target_source_id || ''}:${canonicalCandidate.target_table}.${canonicalCandidate.target_column}`,
      ].sort().join('↔'),
    }];
  }));
  const relationChoicesByKey = new Map();
  for (const entry of relationCandidatesForBatch) {
    const group = relationChoicesByKey.get(entry.groupKey) || [];
    group.push(entry);
    relationChoicesByKey.set(entry.groupKey, group);
  }
  const relationChoices = [...relationChoicesByKey.values()].map((group) => group.sort((left, right) =>
    Number(Boolean(right.candidate.target_column_is_primary_key)) - Number(Boolean(left.candidate.target_column_is_primary_key))
    || Number(left.sourceIsPrimaryKey) - Number(right.sourceIsPrimaryKey)
    || Number(right.candidate.source_coverage || 0) - Number(left.candidate.source_coverage || 0)
  )[0]);

  function confirmBatchRelation(entry, checked) {
    setConfirmedRelations((current) => {
      const next = { ...current };
      if (checked) next[entry.groupKey] = true;
      else delete next[entry.groupKey];
      return next;
    });
  }

  async function saveBatchToWorkspace() {
    if (!batchResults.length || batchResults.some((item) => !verifiedBatchRefs.includes(item.ref)) || registering) return;
    setRegistering(true); setError('');
    try {
      const entityBases = batchResults.map((item) => {
        const sourceTable = item.source_snapshot.tableName;
        const entity = item.suggestions?.entity?.name || sourceTable.replace(/[_\\-\\s]+(.)?/g, (_, char) => char ? char.toUpperCase() : '').replace(/^(.)/, (char) => char.toUpperCase());
        return { item, entity };
      });
      const baseCounts = new Map();
      entityBases.forEach(({ entity }) => baseCounts.set(entity, (baseCounts.get(entity) || 0) + 1));
      const usedEntities = new Set();
      const entityNamesByRef = new Map();
      entityBases.forEach(({ item, entity: baseEntity }) => {
        let entity = baseEntity;
        if (baseCounts.get(baseEntity) > 1) {
          const prefix = (item.source?.name || 'Source').replace(/[_\\-\\s]+(.)?/g, (_, char) => char ? char.toUpperCase() : '').replace(/^(.)/, (char) => char.toUpperCase());
          entity = `${prefix}${baseEntity}`;
        }
        let suffix = 2; const uniqueBase = entity;
        while (usedEntities.has(entity)) entity = `${uniqueBase}${suffix++}`;
        usedEntities.add(entity);
        entityNamesByRef.set(item.ref, entity);
      });
      const tables = entityBases.map(({ item }) => {
        const sourceTable = item.source_snapshot.tableName;
        const primaryKey = item.suggestions?.primary_key?.suggested_column_name || item.suggestions?.primary_key?.column || item.profile.primary_key_candidate || 'id';
        const entity = entityNamesByRef.get(item.ref);
        const fieldMappings = item.suggestions?.mapping?.field_mappings || [];
        const propertyByColumn = new Map(fieldMappings.map((field) => [field.source_column, field]));
        const properties = Object.fromEntries((item.profile.columns || []).map((column) => {
          const field = propertyByColumn.get(column.name);
          return [field?.name || column.name, { column: column.name, label: field?.label || column.name, type: field?.type || (/int|real|num|decimal|float|double/i.test(column.type || '') ? 'number' : /bool/i.test(column.type || '') ? 'boolean' : 'string'), searchable: field?.searchable ?? true, vocabulary_index: field?.vocabulary_index_enabled ?? field?.vocabulary_index_suggested ?? false }];
        }));
        const relations = relationChoices.filter((choice) => choice.resultRef === item.ref && confirmedRelations[choice.groupKey]).flatMap((choice) => {
          const candidate = choice.candidate;
          const target = entityBases.find(({ item: targetItem }) => targetItem.source?.id === candidate.target_source_id && targetItem.profile.table === candidate.target_table);
          const targetEntity = target && entityNamesByRef.get(target.item.ref);
          if (!targetEntity || !candidate.source_column || !candidate.target_column) return [];
          const relationName = `${candidate.source_column}_to_${targetEntity}`.replace(/[^A-Za-z0-9_]/g, '_');
          return [{ name: relationName, label: candidate.target_table, relationship_type: `RELATED_TO_${targetEntity.toUpperCase().replace(/[^A-Z0-9]+/g, '_')}`, foreign_key: candidate.source_column, target_entity: targetEntity, target_key: candidate.target_column, display_property: '' }];
        });
        return { batch_ref: item.ref, kind: item.source_snapshot.mode, ...(item.source_snapshot.mode === 'upload' ? { upload_id: item.source_snapshot.verifiedUploadId || item.source_snapshot.uploadId } : { source_id: item.source_snapshot.sourceId, source_scope: item.source_snapshot.sourceScope, ...(item.source_snapshot.sourceScope === 'project' ? { project_id: item.source_snapshot.projectId } : {}) }), table: sourceTable, entity, label: item.suggestions?.entity?.label || sourceTable, description: item.suggestions?.entity?.description || '', primary_key: primaryKey, display_property: item.suggestions?.mapping?.display_property || '', properties, relations };
      });
      await request('/resource-library/from-import-batch', { method: 'POST', body: JSON.stringify({ name: workspaceResourceName.trim() || '批次匯入資源', visibility_scope: workspaceVisibility, tables }) });
      setVerificationMessage('已保存到資源庫。可到資源庫查看，並在建立專案時套用。');
      navigate('/resources');
    } catch (e) { setError(e.message); }
    finally { setRegistering(false); }
  }

  if (projects.loading) return <main className="page"><Loading /></main>;
  if (projects.error && !workspaceMode) return <main className="page"><PageHeader title="資料導入" description="選擇專案後，可上傳表格或使用已設定的來源。" /><Notice error={projects.error} onRetry={projects.reload} /></main>;

  return <main className="page data-import-page">
    <PageHeader title="資料導入" description="選擇來源、檢視整理建議，並將資料帶入專案或保存為通用資源。" actions={<Link className="button" to="/guide/docs/data-import-sop">完整操作 SOP</Link>} />
    <nav className="data-import-steps" aria-label="資料導入步驟">
      <div className={`data-import-step-indicator ${batchSelections.length ? 'is-complete' : 'is-active'}`}><span>01</span><div><strong>選擇資料來源</strong><small>{batchSelections.length ? `已選 ${batchSelections.length} 張資料表` : '上傳檔案或選擇連線'}</small></div></div>
      <span className="data-import-step-connector" aria-hidden="true" />
      <div className={`data-import-step-indicator ${analysis ? 'is-complete' : batchSelections.length || sourceMode === 'resource' ? 'is-active' : ''}`}><span>02</span><div><strong>{sourceMode === 'resource' ? '套用已整理資源' : 'AI 分析與預覽'}</strong><small>{analysis ? '已產生整理建議' : sourceMode === 'resource' ? '沿用現有 Mapping' : batchSelections.length ? '確認後開始分析' : '完成來源選擇後進行'}</small></div></div>
    </nav>
    <section className="card data-import-source-step">
      <div className="data-import-step-heading"><span className="data-import-step-number">01</span><div><h2>選擇資料來源</h2><p>選擇檔案、連線或已整理資源，並確認本次要處理的資料表。</p></div><label>匯入目標<select value={workspaceMode ? 'workspace' : projectId} onChange={(event) => setImportTarget(event.target.value)}><option value="workspace">通用資源區</option>{editableProjects.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label></div>
      <div className={`data-import-source-layout ${sourceMode === 'resource' ? 'is-resource-mode' : ''}`}>
      <div className="data-import-source-config">
      <div className="data-import-source-tabs" role="group" aria-label="選擇資料來源類型">
        {[["upload", "上傳檔案"], ["source", "資料庫／試算表"], ["resource", "已整理資源"]].map(([value, label]) => <button type="button" aria-pressed={sourceMode === value} className={sourceMode === value ? 'active' : ''} key={value} onClick={() => { setSourceMode(value); setConsent(false); setSourceSchema(null); setSourceId(''); setResourceId(''); if (value === 'source' && !workspaceMode && projectId) setWorkspaceSourceProjectId(projectId); }}>{label}</button>)}
      </div>
      {sourceMode === 'upload' ? <>
      <div className={`data-import-dropzone ${filesDragging ? 'is-dragging' : ''}`} onDragOver={(event) => { event.preventDefault(); setFilesDragging(true); }} onDragLeave={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) setFilesDragging(false); }} onDrop={(event) => { event.preventDefault(); setFilesDragging(false); selectFiles(event.dataTransfer.files); }}>
        <span className="data-import-upload-icon" aria-hidden="true">↑</span><strong>拖放表格檔案到這裡</strong><span>或選取 CSV、TSV、Excel 檔案，可一次加入多份</span>
        <label className="button data-import-browse">選擇檔案<input type="file" multiple accept=".csv,.tsv,.xlsx,text/csv,text/tab-separated-values,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" onChange={(event) => { selectFiles(event.target.files); event.target.value = ''; }} /></label>
      </div>
      {files.length > 0 && <div className="data-import-pending-files"><div className="data-import-list-heading"><strong>待上傳檔案</strong><span>{files.length} 個</span></div><ul>{files.map((file) => <li key={`${file.name}-${file.size}-${file.lastModified}`}><span className="data-import-file-mark" aria-hidden="true">{file.name.toLowerCase().endsWith('.xlsx') ? 'XLSX' : file.name.toLowerCase().endsWith('.tsv') ? 'TSV' : 'CSV'}</span><span>{file.name}<small>{Math.max(1, Math.round(file.size / 1024))} KB</small></span></li>)}</ul></div>}
      <div className="actions data-import-upload-actions"><button className="primary" disabled={!files.length || busy || batchSelections.length >= 20} onClick={uploadFile}>{busy ? '上傳並讀取中…' : `上傳並加入本次資料清單${files.length ? ` · ${files.length} 個檔案` : ''}`}</button></div>
      {verificationMessage && !analysis && <p className="muted" role="status">{verificationMessage}</p>}
      {imports.loading ? <Loading text="載入檔案…" /> : imports.data?.imports?.length ? <div className="data-import-upload-list"><div className="data-import-list-heading"><strong>已上傳檔案</strong><span>{imports.data.imports.length} 個檔案</span></div><ul>{imports.data.imports.map((item) => <li key={item.id} className={uploadId === item.id ? 'is-selected' : ''}><span className="data-import-file-mark" aria-hidden="true">CSV</span><span className="data-import-file-info"><strong>{item.name}</strong><small>{item.tables?.length || 0} 張工作表 · v{item.revision || 1}</small></span><span className="data-import-file-tables">{item.tables?.map((table) => table.name).join('、') || '無可用工作表'}</span><button type="button" disabled={busy} onClick={() => { setUploadId(item.id); setTableName(item.tables?.[0]?.name || ''); setSourceVerified(false); setConsent(false); }}>選用</button><button type="button" className="data-import-delete-file" disabled={busy} onClick={() => deleteUpload(item)}>刪除</button></li>)}</ul></div> : null}
      {imports.data?.imports?.length ? <div className="form-grid" style={{ marginTop: 16 }}>
        <label>暫存檔案<select value={uploadId} onChange={(event) => { setUploadId(event.target.value); setSourceVerified(false); setVerificationMessage(''); setConsent(false); }}>
          {imports.data.imports.map((item) => <option value={item.id} key={item.id}>{item.name} · v{item.revision || 1}{item.source_id ? ' · 已加入來源' : ''}</option>)}
        </select></label>
        <label>工作表／資料表<select value={selectedTable?.name || ''} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setConsent(false); }}>
          {tables.map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count} 列{upload?.registered_tables?.includes(item.name) ? ' · 已保存整理規則' : ''}）</option>)}
        </select></label>
      </div> : null}
        {(workspaceMode || sourceMode === 'upload') && tables.length > 1 && <p className="muted">此檔案有 {tables.length} 張工作表，可逐張導入。</p>}
      </> : sourceMode === 'source' ? <>
        <div className="form-grid" style={{ marginTop: 16 }}>
        {workspaceMode && <label>連線範圍<select value={workspaceSourceScope} onChange={(event) => { setWorkspaceSourceScope(event.target.value); setSourceId(''); setSourceSchema(null); setTableName(''); }}><option value="user">我的通用連線</option><option value="project">可存取專案中的來源</option></select></label>}
        {workspaceMode && workspaceSourceScope === 'project' && <label>來源所屬專案<select value={workspaceSourceProjectId} onChange={(event) => { setWorkspaceSourceProjectId(event.target.value); setSourceId(''); setSourceSchema(null); setTableName(''); }}><option value="">選擇可存取專案</option>{(projects.data?.projects || []).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
        <label>{workspaceMode && workspaceSourceScope === 'user' ? '個人連線' : '專案資料來源'}<select value={sourceId} onChange={(event) => loadSavedSource(event.target.value)}><option value="">選擇一個已啟用來源</option>{sourceOptions.filter((item) => item.active && item.source_type !== 'prepared_dataset').map((item) => <option key={item.id} value={item.id}>{item.name}（{{ uploaded_file: '系統上傳檔', http_json: 'HTTP JSON API', google_sheets: 'Google 試算表', postgresql: 'PostgreSQL 資料庫', sqlite: 'SQLite 資料庫' }[item.source_type] || item.source_type}）</option>)}</select></label>
          <label>資料表／工作表<select value={selectedTable?.name || ''} disabled={!sourceSchema} onChange={(event) => { setTableName(event.target.value); setAnalysis(null); setConsent(false); }}>{(tables || []).map((item) => <option value={item.name} key={item.name}>{item.name}（{item.row_count ?? '未知'} 列{selectedSource?.config?.transformations?.[item.name] ? ' · 已保存整理規則' : ''}）</option>)}</select></label>
        </div>
        {sourceSchema?.tables?.length > 1 && <p className="muted">此來源有 {sourceSchema.tables.length} 張表，可逐張導入。</p>}
        {(!workspaceMode || workspaceSourceScope === 'user') && <details className="data-import-connection-form"><summary>{workspaceMode ? '新增個人連線' : '新增此專案的資料來源'}</summary><form onSubmit={saveImportSource}>
          <div className="form-grid">
            <label>連線名稱<input required maxLength={120} value={sourceForm.name} onChange={(event) => setSourceForm({ ...sourceForm, name: event.target.value })} placeholder="例如：實驗室資料 API" /></label>
            <label>來源類型<select value={sourceForm.source_type} onChange={(event) => setSourceForm({ ...sourceForm, source_type: event.target.value })}><option value="postgresql">PostgreSQL 資料庫</option>{!workspaceMode && <option value="sqlite">SQLite 資料庫</option>}<option value="google_sheets">Google 試算表</option><option value="http_json">HTTP JSON API</option></select></label>
            {sourceForm.source_type === 'postgresql' ? <><label>Host<input required value={sourceForm.host} onChange={(event) => setSourceForm({ ...sourceForm, host: event.target.value })} placeholder="例如 127.0.0.1" /></label><label>Port<input required type="number" min="1" max="65535" value={sourceForm.port} onChange={(event) => setSourceForm({ ...sourceForm, port: event.target.value })} /></label><label>Database<input required value={sourceForm.database} onChange={(event) => setSourceForm({ ...sourceForm, database: event.target.value })} /></label><label>Username<input required value={sourceForm.username} onChange={(event) => setSourceForm({ ...sourceForm, username: event.target.value })} /></label><label>密碼<input required type="password" autoComplete="new-password" value={sourceForm.password} onChange={(event) => setSourceForm({ ...sourceForm, password: event.target.value })} /></label></>
              : sourceForm.source_type === 'sqlite' ? <label>SQLite 路徑<input required value={sourceForm.path} onChange={(event) => setSourceForm({ ...sourceForm, path: event.target.value })} placeholder="SogaVKG 主機上的 .db 檔案路徑" /><small>路徑是 SogaVKG 後端主機可讀取的位置。</small></label>
                : sourceForm.source_type === 'google_sheets' ? <><label>試算表 ID<input required value={sourceForm.spreadsheet_id} onChange={(event) => setSourceForm({ ...sourceForm, spreadsheet_id: event.target.value })} /></label><label>Service Account JSON<input required type="file" accept=".json,application/json" onChange={async (event) => { const file = event.target.files?.[0]; if (!file) return; try { const text = await file.text(); const value = JSON.parse(text); if (value.type !== 'service_account' || !value.private_key || !value.client_email) throw new Error('憑證格式無效'); setSourceForm((current) => ({ ...current, service_account_json: text })); setError(''); } catch (e) { setError(e.message); } }} /></label></>
                  : <>
                    <label>HTTPS Base URL<input required type="url" value={sourceForm.base_url || ''} onChange={(event) => setSourceForm({ ...sourceForm, base_url: event.target.value })} placeholder="https://api.example.com" /></label>
                    <label>驗證方式<select value={sourceForm.auth_type || 'none'} onChange={(event) => setSourceForm({ ...sourceForm, auth_type: event.target.value })}><option value="none">無驗證</option><option value="bearer">Bearer Token</option><option value="api_key">API Key</option><option value="basic">Basic 帳密</option></select></label>
                    {sourceForm.auth_type === 'bearer' && <label>Bearer Token<input required type="password" autoComplete="new-password" value={sourceForm.api_token || ''} onChange={(event) => setSourceForm({ ...sourceForm, api_token: event.target.value })} /></label>}
                    {sourceForm.auth_type === 'api_key' && <><label>API Key 標頭名稱<input required value={sourceForm.api_key_header || 'X-API-Key'} onChange={(event) => setSourceForm({ ...sourceForm, api_key_header: event.target.value })} /></label><label>API Key<input required type="password" autoComplete="new-password" value={sourceForm.api_token || ''} onChange={(event) => setSourceForm({ ...sourceForm, api_token: event.target.value })} /></label></>}
                    {sourceForm.auth_type === 'basic' && <><label>API 帳號<input required value={sourceForm.api_username || ''} onChange={(event) => setSourceForm({ ...sourceForm, api_username: event.target.value })} /></label><label>API 密碼<input required type="password" autoComplete="new-password" value={sourceForm.api_password || ''} onChange={(event) => setSourceForm({ ...sourceForm, api_password: event.target.value })} /></label></>}
                    <label>匯入 OpenAPI 規格（JSON／YAML）<input type="file" accept=".json,.yaml,.yml,application/json,text/yaml" onChange={(event) => importOpenApiSpec(event.target.files?.[0])} /></label>
                    {openApiOperations.some((item) => item.can_list !== false) && <div className="form-grid"><label>選擇 GET 端點<select value={selectedOpenApiOperation} onChange={(event) => setSelectedOpenApiOperation(event.target.value)}><option value="">選擇規格中的端點</option>{openApiOperations.filter((item) => item.can_list !== false).map((item) => <option key={`${item.path}:${item.operation_id}`} value={item.path}>{item.summary} · {item.path}</option>)}</select></label><div className="actions"><button type="button" disabled={!selectedOpenApiOperation} onClick={addOpenApiOperation}>加入選取端點</button></div></div>}
                    <fieldset className="data-import-api-resources"><legend>API 資源（每個資源會成為一張可 Mapping 的資料表）</legend>
                      {apiResources.map((resource, index) => <div className="data-import-api-resource" key={`${index}:${resource.name}`}><div className="form-grid"><label>資料表名稱<input required value={resource.name} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, name: event.target.value } : item))} /></label><label>GET 路徑<input required value={resource.path} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, path: event.target.value } : item))} placeholder="/v1/assets" /></label><label>資料列 JSON 路徑<input value={resource.records_path} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, records_path: event.target.value } : item))} placeholder="data.items；根陣列留白" /></label><label>分頁方式<select value={resource.pagination_type} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, pagination_type: event.target.value } : item))}><option value="auto">自動辨識（建議）</option><option value="none">單次回應</option><option value="offset">進階：Offset</option><option value="page">進階：Page</option><option value="cursor">進階：Cursor</option></select></label>{!['none', 'auto'].includes(resource.pagination_type) && <><label>每頁筆數<input type="number" min="1" max="500" value={resource.page_size} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, page_size: event.target.value } : item))} /></label><label>最多頁數<input type="number" min="1" max="100" value={resource.max_pages} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, max_pages: event.target.value } : item))} /></label>{resource.pagination_type === 'offset' && <label>Offset 參數名<input value={resource.offset_param} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, offset_param: event.target.value } : item))} /></label>}{resource.pagination_type === 'page' && <label>Page 參數名<input value={resource.page_param} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, page_param: event.target.value } : item))} /></label>}{resource.pagination_type === 'cursor' && <><label>Cursor 參數名<input value={resource.cursor_param} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, cursor_param: event.target.value } : item))} /></label><label>下一頁 Cursor JSON 路徑<input value={resource.cursor_path} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, cursor_path: event.target.value } : item))} /></label></>}</>}</div><details><summary>進階查詢參數（選填）</summary><div className="form-grid"><label>固定查詢參數（JSON）<textarea rows="3" value={resource.params_text} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, params_text: event.target.value } : item))} placeholder={'{\n  "status": "active"\n}'} /></label><label>欄位參數對應（JSON）<textarea rows="3" value={resource.filter_params_text} onChange={(event) => setApiResources((current) => current.map((item, i) => i === index ? { ...item, filter_params_text: event.target.value } : item))} placeholder={'{\n  "asset_code": "code"\n}'} /></label></div></details>{apiResources.length > 1 && <button type="button" onClick={() => setApiResources((current) => current.filter((_, i) => i !== index))}>移除此資源</button>}</div>)}
                      <button type="button" onClick={() => setApiResources((current) => [...current, { name: `resource_${current.length + 1}`, path: '', records_path: '', pagination_type: 'auto', page_size: '50', max_pages: '100', offset_param: 'offset', limit_param: 'limit', page_param: 'page', page_size_param: 'page_size', cursor_param: 'cursor', cursor_path: 'next_cursor', pagination_overrides_text: '{}', params_text: '{}', filter_params_text: '{}', api_parameters: [], lookup: null }])}>＋新增 API 資源</button>
                    </fieldset>
                    <details><summary>進階 API 參數</summary><label>進階分頁參數（所有資源共用 JSON）<textarea rows="3" value={apiPaginationAdvanced} onChange={(event) => setApiPaginationAdvanced(event.target.value)} placeholder={'{\n  "offset_param": "start",\n  "limit_param": "count",\n  "cursor_path": "paging.next_cursor"\n}'} /></label></details>
                    <p className="muted">系統會依 OpenAPI 和 API 參數自動處理分頁與欄位查詢；一般情況不用填分頁參數。僅支援唯讀 HTTPS GET，憑證會加密保存。</p>
                  </>}
          </div><p className="muted">先測試連線並讀取資料表，成功後才會保存到目前匯入目標；密碼或 API 憑證會加密保存。</p><div className="actions"><button className="primary" disabled={busy}>{busy ? '測試並保存中…' : '測試連線並載入資料表'}</button></div></form></details>}
        {verificationMessage && !analysis && <p className="muted" role="status">{verificationMessage}</p>}
        {(workspaceMode && workspaceSourceScope === 'user' ? personalSources.loading : sources.loading) && <Loading text="載入資料來源…" />}{(workspaceMode && workspaceSourceScope === 'user' ? personalSources.error : sources.error) && <Notice error={workspaceMode && workspaceSourceScope === 'user' ? personalSources.error : sources.error} onRetry={workspaceMode && workspaceSourceScope === 'user' ? personalSources.reload : sources.reload} />}{error && !sourceSchema && <Notice error>{error}</Notice>}
      </> : <div className="resource-source-picker"><label>選擇資源包<select value={resourceId} onChange={(event) => setResourceId(event.target.value)}><option value="">選擇可查看的資源</option>{(reusableResources.data?.resources || []).map((resource) => <option key={resource.id} value={resource.id}>{resource.name} · {resource.package?.mappings?.length || 0} 個實體</option>)}</select></label>{reusableResources.loading && <Loading text="載入可用資源…" />}{reusableResources.error && <Notice error={reusableResources.error} onRetry={reusableResources.reload} />}{selectedResource && <div className="resource-source-summary"><strong>{selectedResource.name}</strong><p>{(selectedResource.package?.mappings || []).map((mapping) => mapping.label || mapping.entity).join('、')}</p><small>來源描述與 Mapping 會一起套用；密碼及外部憑證需在目標專案另行設定。</small></div>}</div>}
      {workspaceMode && <div className="form-grid" style={{ marginTop: 16 }}><label>資源名稱<input value={workspaceResourceName} onChange={(event) => setWorkspaceResourceName(event.target.value)} placeholder="例如：實驗設備與維護工單" /></label><label>保存可見範圍<select value={workspaceVisibility} onChange={(event) => setWorkspaceVisibility(event.target.value)}><option value="private">私人（只有我和管理者）</option><option value="organization">組織內所有登入使用者</option></select></label></div>}
      {sourceMode !== 'resource' && <div className="actions" style={{ marginTop: 16 }}><button type="button" disabled={!selectedTable || busy || batchSelections.length >= 20 || (sourceMode === 'upload' ? !uploadId : !sourceId || workspaceMode && workspaceSourceScope === 'project' && !workspaceSourceProjectId)} onClick={addSelectedTable}>加入所選資料表</button><small>將上方選取的一張表加入右側本次資料清單。</small></div>}
      </div>
      {sourceMode !== 'resource' && <aside className={`data-import-batch ${batchSelections.length ? 'has-items' : 'is-empty'}`} aria-label="本次選取資料表">
        <div className="data-import-list-heading"><div><strong>本次資料清單</strong><small>{batchSelections.length ? '已加入的資料表會一起交由 AI 比對。' : '選擇來源並加入資料表。'}</small></div><span>{batchSelections.length} / 20</span></div>
        {batchSelections.length ? <ul>{batchSelections.map((item) => <li key={item.ref}><span className="data-import-file-mark" aria-hidden="true">{item.kind === 'upload' ? 'CSV' : 'DB'}</span><span className="data-import-file-info"><strong>{item.table}</strong><small>{item.sourceName} · {item.kind === 'upload' ? '上傳檔案' : '資料來源'}</small></span><button type="button" aria-label={`移除 ${item.table}`} onClick={() => { setBatchSelections((current) => current.filter((entry) => entry.ref !== item.ref)); setBatchResults([]); setAnalysis(null); }}>移除</button></li>)}</ul> : <div className="data-import-list-empty"><span aria-hidden="true">＋</span><p>加入資料表後，會列在這裡</p></div>}
        {batchSelections.length > 0 && <button type="button" className="data-import-clear-list" onClick={() => { setBatchSelections([]); setBatchResults([]); setAnalysis(null); setVerifiedBatchRefs([]); setConfirmedRelations({}); }}>清空清單</button>}
      </aside>}
      </div>
      {selectedTable?.header_issues && (selectedTable.header_issues.blank_headers.length || selectedTable.header_issues.duplicate_headers.length) ? <Notice error>{`欄名需要先修正：空白欄 ${selectedTable.header_issues.blank_headers.length} 個；重複欄名 ${selectedTable.header_issues.duplicate_headers.join('、') || '無'}`}</Notice> : null}
    </section>
    <section className="card data-import-ai-step">
      <div className="data-import-step-heading"><span className="data-import-step-number">02</span><div><h2>{sourceMode === 'resource' ? '套用已整理資源' : 'AI 分析與預覽'}</h2><p>{sourceMode === 'resource' ? '已整理資源保留原有 Mapping，可直接套用至目標專案。' : 'AI 會依據本次選取的資料表提出整理建議，並提供修改前後預覽。'}</p></div></div>
      {sourceMode === 'resource' ? <div className="data-import-resource-apply"><p className="data-import-step-hint">此資源已完成 Mapping，可以直接套用到目標專案。</p><button className="primary" disabled={!selectedResource || !projectId || registering || busy} onClick={applySavedResource}>{registering ? '套用中…' : projectId ? '套用資源 Mapping 至目標專案' : '請先選擇專案'}</button>{!projectId && <p className="muted">選擇專案作為匯入目標後，即可套用已整理資源。</p>}</div> : <>
        <div className="data-import-consent"><label><input type="checkbox" checked={consent} onChange={(event) => setConsent(event.target.checked)} />同意將欄位名稱、資料統計及最多 10 筆樣本資料送至 AI 分析</label></div>
        {!workspaceMode && relationTables.length > 0 && <details>
          <summary>指定要比對的既有表{additionalRelationEntities.length > 0 && `（已選 ${additionalRelationEntities.length} 張）`}</summary>
          <label>篩選既有表<input type="search" value={relationTableFilter} onChange={(event) => setRelationTableFilter(event.target.value)} /></label>
          <div className="data-import-consent">{visibleRelationTables.map((item) => {
            const checked = additionalRelationEntities.includes(item.entity);
            const table = item.ingestion?.source_table || item.source?.table;
            return <label key={item.entity}><input type="checkbox" checked={checked} disabled={busy || (!checked && additionalRelationEntities.length >= 30)}
              onChange={() => setRelationSelection({ projectId, entities: checked ? additionalRelationEntities.filter((entity) => entity !== item.entity) : [...additionalRelationEntities, item.entity] })} />
              {item.label || item.entity}{table && table !== item.label && ` · ${table}`}</label>;
          })}{!visibleRelationTables.length && <p>沒有符合的資料表。</p>}</div>
        </details>}
        <div className="data-import-ai-action"><span>{batchSelections.length ? `準備分析 ${batchSelections.length} 張資料表` : '請先完成步驟 1，選取要分析的資料表'}</span><button className="primary" disabled={!batchSelections.length || !consent || busy} onClick={analyze}>{busy ? '分析中…' : `開始 AI 分析${batchSelections.length ? ` · ${batchSelections.length} 張表` : ''}`}</button></div>
      </>}
    </section>
    <Notice error={error || imports.error} onRetry={imports.error ? imports.reload : undefined} />
    {analysis && <section className="card data-import-result" aria-label="AI 資料整理結果">
      {relationChoices.length > 0 && <section className="data-import-unified-relations" aria-label="本次資料關聯建議">
        <div className="data-import-unified-relations-heading"><div><h3>本次批次的關聯建議</h3><p>已合併各資料表的建議；每條關係只需確認一次。</p></div><span>{relationChoices.filter((entry) => confirmedRelations[entry.groupKey]).length} / {relationChoices.length} 已確認</span></div>
        <div className="data-import-unified-relations-list">{relationChoices.map((entry) => {
          const candidate = entry.candidate;
          const sourceResult = batchResults.find((item) => item.ref === entry.resultRef);
          const targetInBatch = batchResults.some((item) => item.source?.id === candidate.target_source_id && item.profile?.table === candidate.target_table);
          const targetMapped = Boolean(candidate.target_mapping_exists && candidate.target_entity);
          const targetAvailable = targetInBatch || (!workspaceMode && targetMapped);
          const targetKeyValid = Boolean(candidate.target_column_is_primary_key);
          const checked = Boolean(confirmedRelations[entry.groupKey]);
          const sourceLabel = sourceResult?.suggestions?.entity?.label || entry.sourceTable;
          const targetLabel = candidate.target_entity_label || candidate.target_entity || candidate.target_table;
          const cardinalityLabel = { many_to_one: '多對一', one_to_many: '一對多', one_to_one: '一對一' }[entry.suggestion.cardinality] || '';
          const hint = !targetKeyValid
            ? '目標欄位尚未確認為唯一鍵，不能安全建立此關係。'
            : !targetAvailable
              ? '請將目標資料表加入本批次，或先在專案建立其 Mapping。'
              : targetInBatch
                ? '確認後會與本批次 Mapping 一起帶入專案。'
                : '確認後會連到專案中既有的 Mapping。';
          return <label className="data-import-relation-choice" key={entry.groupKey}>
            <input type="checkbox" checked={checked} disabled={!targetAvailable || !targetKeyValid} onChange={(event) => confirmBatchRelation(entry, event.target.checked)} />
            <span><strong>{sourceLabel}</strong> <code>{entry.sourceTable}.{candidate.source_column}</code> <span aria-hidden="true">→</span> <strong>{targetLabel}</strong> <code>{candidate.target_table}.{candidate.target_column}</code>
              <small>{cardinalityLabel ? `${cardinalityLabel} · ` : ''}{entry.suggestion.reason || `樣本值涵蓋率：${Math.round((candidate.source_coverage || 0) * 100)}%。`} {hint}</small>
            </span>
          </label>;
        })}</div>
      </section>}
      {relationDiscovery?.existing_table_count > 0 && <p role="status">
        已比對 {relationDiscovery.sampled_table_count} 張候選表（專案有 {relationDiscovery.existing_table_count} 張可供比對的既有表）。
        {relationDiscovery.unavailable_tables?.length > 0 && ` 無法讀取：${relationDiscovery.unavailable_tables.map((item) => item.table).join('、')}。`}
      </p>}
      {relationDiscovery?.unavailable_requested_entities?.length > 0 && <p role="status">
        指定的 Entity 中，有些來源未啟用或其資料表已在本次匯入範圍內：{relationDiscovery.unavailable_requested_entities.join('、')}。
      </p>}
      {batchResults.length > 1 && <nav className="data-import-result-tabs" aria-label="分析結果資料表">{batchResults.map((result) => <button type="button" key={result.ref} className={analysis.ref === result.ref ? 'active' : ''} aria-current={analysis.ref === result.ref ? 'page' : undefined} onClick={() => selectBatchResult(result)}>{result.profile.table}<small>{result.source.name}</small></button>)}</nav>}
      {analysis.relation_discovery?.candidate_tables?.some((table) => table.sampled) && !analysis.relation_discovery.overlap_found && <p>這張表的樣本未找到足以提出關係建議的鍵值交集。</p>}
      <div className="data-import-chat">
        <div className="data-import-avatar" aria-hidden="true">AI</div>
        <div className="data-import-message">
          <div className="data-import-speaker">資料整理助手</div>
          <p>{suggestions?.summary || `我看過「${analysisTableName}」的欄位與資料，以下列出有依據的建議。`}</p>
          {suggestions?.entity?.description && <p><strong>資料類型描述：</strong>{suggestions.entity.description}</p>}
          {suggestions?.user_instructions?.filter((item) => item.step !== '資料關係').map((item, index) => <p key={`${item.step}-${index}`}><strong>{item.step}：</strong>{item.action}{item.reason ? ` ${item.reason}` : ''}</p>)}
          {suggestions?.mapping?.field_mappings?.length > 0 && <details className="data-import-field-mapping"><summary>檢視 AI 建議欄位對應（{suggestions.mapping.field_mappings.length} 欄）</summary><div className="table-scroll"><table><thead><tr><th>來源欄位</th><th>Mapping 屬性</th><th>顯示名稱</th><th>節點顯示</th><th>納入詞彙表 <span title="系統會保留此欄的原始詞值和來源欄位，供 AI 查詢時尋找候選值。相似寫法不會自動合併。" aria-label="詞彙表說明" role="img">ⓘ</span></th></tr></thead><tbody>{suggestions.mapping.field_mappings.map((field) => <tr key={field.source_column}><td><code>{field.source_column}</code></td><td><code>{field.name}</code></td><td>{field.label}</td><td>{field.name === suggestions.mapping.display_property ? '是' : ''}</td><td><label><input type="checkbox" checked={field.vocabulary_index_enabled ?? field.vocabulary_index_suggested ?? false} onChange={(event) => updateVocabularySelection(analysis.ref, field.source_column, event.target.checked)} />{field.vocabulary_index_suggested ? 'AI 建議' : ''}</label>{field.vocabulary_reason && <small title={field.vocabulary_reason} style={{ display: 'block', maxWidth: 220 }}>{field.vocabulary_reason}</small>}</td></tr>)}</tbody></table></div></details>}
          {suggestions?.primary_key?.generate_platform_id && <details className="data-import-source-guide"><summary>查看 {sourceEditGuide.title} 的修改方式</summary><p>{sourceEditGuide.body}</p>{sourceEditGuide.code && <pre><code>{sourceEditGuide.code}</code></pre>}</details>}
          {suggestions?.cleanup_suggestions?.length > 0 && <p><strong>這次預覽的整理：</strong>{suggestions.cleanup_suggestions.filter((item) => item.apply_by_default).map((item) => item.operation === 'trim_whitespace' ? `移除「${item.column}」前後空白` : `將「${item.column}」空白字串轉成空值`).join('；') || '沒有欄位清理操作'}。下方右側可查看結果。</p>}
          {suggestions?.primary_key?.action === 'keep_existing' && !suggestions?.user_instructions?.length && !suggestions?.relation_suggestions?.length && !suggestions?.cleanup_suggestions?.length && <p className="muted">目前沒有其他必須修改的項目。</p>}
          <p className="data-import-meta">{analysis.source.name} · 分析 {analysis.profile.sampled_rows} / {analysis.profile.total_rows ?? '未知'} 列{analysis.profile.sampled ? '（抽樣）' : ''} · {batchUsedAi ? '由 AI 產生建議' : '目前使用自動建議'}</p>
        </div>
      </div>
      <div className="data-import-preview-heading"><div><h2>修改前後預覽</h2><p>左側是目前資料，右側是套用建議後的預覽。</p></div></div>
      <div className="data-import-preview-grid"><PreviewTable title="修改前" rows={analysis.preview.original_rows} /><PreviewTable title="修改後" rows={analysis.preview.rows} originalRows={analysis.preview.original_rows} highlightChanges illustrativeColumns={analysis.preview.illustrative_columns} reorderedColumns={analysis.preview.reordered_columns} /></div>
      {suggestions?.primary_key?.generate_platform_id && <p className="data-import-footnote">綠色欄位是建議新增的主鍵；儲存格中的「參考」值只展示建議格式，不會寫入來源。請依相同格式為每筆資料填入穩定且唯一的值。</p>}
      {!workspaceMode && batchResults.length === 1 && <div className="data-import-next"><div><strong>{sourceVerified ? '來源主鍵已確認' : suggestions?.primary_key?.action === 'review' ? '需要重新檢查主鍵' : '先修改來源再繼續'}</strong><span>{suggestions?.primary_key?.action === 'keep_existing' ? `將沿用「${keyColumn}」作為主鍵，可直接前往 Mapping。` : suggestions?.primary_key?.action === 'review' ? `系統尚未完成「${keyColumn}」的完整資料檢查，請重新讀取並分析後再確認。` : analysis.source_snapshot?.mode === 'upload' ? `請先重新上傳修改後的檔案（目前建議欄位：${keyColumn}），再檢查新檔案。` : `在來源新增「${keyColumn}」並填入穩定值後，重新讀取來源欄位。`}</span>{verificationMessage && <span role="status">{verificationMessage}</span>}</div><div className="actions"><button disabled={busy || registering} onClick={verifyUpdatedSource}>{busy ? '讀取中…' : '重新讀取並確認欄位'}</button><button className="primary" disabled={!sourceVerified || registering || busy} onClick={continueToMapping}>{registering ? '準備來源…' : '前往 Mapping 建置'}</button></div></div>}
      {workspaceMode ? <div className="data-import-next data-import-batch-next"><div><strong>保存通用資源</strong><span>批次資料表、Mapping 草稿和來源檔案會保存到資源庫；不會寫回原始檔。</span><small>已確認 {verifiedBatchRefs.filter((ref) => batchResults.some((item) => item.ref === ref)).length} / {batchResults.length} 張</small></div><button className="primary" disabled={registering || busy || batchResults.some((item) => !verifiedBatchRefs.includes(item.ref))} onClick={saveBatchToWorkspace}>{registering ? '保存中…' : `保存 ${batchResults.length} 張表至資源庫`}</button></div> : batchResults.length > 1 && <div className="data-import-next data-import-batch-next"><div><strong>批次 Mapping</strong><span>將 {batchResults.length} 張已確認的資料表一起帶入建置頁，保留各自來源，並可設定跨表關係。</span><small>已確認 {verifiedBatchRefs.filter((ref) => batchResults.some((item) => item.ref === ref)).length} / {batchResults.length} 張</small></div><button className="primary" disabled={registering || busy || batchResults.some((item) => !verifiedBatchRefs.includes(item.ref))} onClick={continueBatchToMapping}>{registering ? '準備批次來源…' : '批次帶入 Mapping'}</button></div>}
    </section>}
  </main>;
}
