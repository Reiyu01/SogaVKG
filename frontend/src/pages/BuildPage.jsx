import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiUrl } from '../config';
import { authenticatedFetch, formatApiError, invalidateProjectView } from '../api';

function toPascalCase(value) {
  return value
    .replace(/[_\-\s]+(.)?/g, (_, chr) =>
      chr ? chr.toUpperCase() : ''
    )
    .replace(/^(.)/, (chr) =>
      chr.toUpperCase()
    );
}

function mapColumnType(type = '') {
  const value = type.toUpperCase();

  if (
    value.includes('INT') ||
    value.includes('REAL') ||
    value.includes('NUM') ||
    value.includes('DECIMAL') ||
    value.includes('FLOAT') ||
    value.includes('DOUBLE')
  ) {
    return 'number';
  }

  if (
    value.includes('BOOL')
  ) {
    return 'boolean';
  }

  return 'string';
}

function mappingKey(entity) {
  return `${entity.sourceId || 'adhoc'}::${entity.sourceTable}`;
}

function applyEntityTemplate(sourceEntity, definition, allTemplateRelations = [], availableEntities = []) {
  if (!definition) return sourceEntity;
  const columnByLowerName = new Map(sourceEntity.properties.map((property) => [property.column.toLowerCase(), property.column]));
  const propertyByColumn = new Map();
  Object.entries(definition.properties || {}).forEach(([propertyName, propertyDefinition]) => {
    const column = (propertyDefinition.columns || []).map((candidate) => columnByLowerName.get(candidate.toLowerCase())).find(Boolean);
    if (column) propertyByColumn.set(column, { propertyName, type: propertyDefinition.type });
  });
  const usedNames = new Set();
  const properties = sourceEntity.properties.map((property) => {
    const match = propertyByColumn.get(property.column);
    const name = match?.propertyName || property.property;
    if (usedNames.has(name)) return property;
    usedNames.add(name);
    return { ...property, property: name, type: match?.type || property.type };
  });
  const primaryKey = (definition.primary_key_candidates || []).map((candidate) => columnByLowerName.get(candidate.toLowerCase())).find(Boolean) || sourceEntity.primaryKey;
  const columnFor = (entity, propertyName) => {
    const property = entity.properties?.find?.((item) => item.property === propertyName);
    if (property) return property.column;
    return entity.properties?.[propertyName]?.column;
  };
  const templateRelations = allTemplateRelations.filter((relation) => relation.source_entity === definition.entity);
  const suggestedRelations = templateRelations.flatMap((relation) => {
    const target = availableEntities.find((item) => item.entity === relation.target_entity);
    const foreignKey = columnFor({ ...sourceEntity, properties }, relation.source_property);
    const targetKey = target && columnFor(target, relation.target_property);
    if (!foreignKey || !targetKey) return [];
    return [{ name: relation.relation_name, label: relation.relation_name, relationshipType: relation.relation_name.toUpperCase(), foreignKey, targetEntity: relation.target_entity, targetKey, displayProperty: relation.display_property || relation.target_property }];
  });
  const existingRelations = sourceEntity.relations || [];
  const relations = existingRelations.map((relation) => {
    const equivalent = suggestedRelations.find((suggestion) => suggestion.foreignKey === relation.foreignKey && suggestion.targetEntity === relation.targetEntity && suggestion.targetKey === relation.targetKey);
    return equivalent ? { ...relation, ...equivalent } : relation;
  });
  suggestedRelations.forEach((suggestion) => {
    if (!relations.some((relation) => relation.name === suggestion.name || (relation.foreignKey === suggestion.foreignKey && relation.targetEntity === suggestion.targetEntity && relation.targetKey === suggestion.targetKey))) relations.push(suggestion);
  });
  return { ...sourceEntity, entity: definition.entity, label: definition.label, nodeLabel: definition.entity, primaryKey, properties, relations };
}

function applyMappingTemplate(sourceEntities, template, availableEntities = []) {
  if (!template) return sourceEntities;
  const templateEntities = template.entities || [];
  const mapped = sourceEntities.map((sourceEntity) => {
    const tableName = sourceEntity.sourceTable.toLowerCase();
    const definition = templateEntities.find((candidate) => (candidate.table_candidates || []).some((name) => name.toLowerCase() === tableName));
    return definition ? applyEntityTemplate(sourceEntity, definition) : sourceEntity;
  });
  return mapped.map((sourceEntity) => {
    const definition = templateEntities.find((candidate) => candidate.entity === sourceEntity.entity);
    return definition ? applyEntityTemplate(sourceEntity, definition, template.relations, [...mapped, ...availableEntities]) : sourceEntity;
  });
}

const steps = [
  '選擇資料來源',
  '選擇要使用的資料',
  '命名資料類型與欄位',
  '確認資料關係',
  '檢查模型',
  '發布並探索',
];

function readBuildDraft(projectId) {
  if (!projectId || typeof window === 'undefined') return null;
  try {
    const raw = window.sessionStorage.getItem(`sogavkg:builder-draft:${projectId}`);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}

function restoredSelectionKeys(draft) {
  const selected = draft?.selectedTables || [];
  return selected.map((key) => {
    if (String(key).includes('::')) return key;
    const entity = (draft?.entities || []).find((item) => item.sourceTable === key);
    return entity ? mappingKey(entity) : key;
  });
}



function Card({ title, children }) {
  return (
    <div
      style={{
        background: '#fff',
        border: '1px solid #e5e7eb',
        borderRadius: 12,
        padding: 20,
        marginBottom: 18,
      }}
    >
      <h3 style={{ margin: '0 0 16px', fontSize: 16 }}>{title}</h3>
      {children}
    </div>
  );
}

function HelpTip({ children }) {
  const [open, setOpen] = useState(false);
  return (
    <span
      onMouseEnter={() => setOpen(true)}
      onMouseLeave={() => setOpen(false)}
      style={{ position: 'relative', display: 'inline-flex', marginLeft: 5, verticalAlign: 'middle' }}
    >
      <span aria-label="說明" style={{ width: 15, height: 15, borderRadius: '50%', background: '#667085', color: '#fff', fontSize: 11, lineHeight: '15px', textAlign: 'center', cursor: 'help' }}>?</span>
      {open && <span role="tooltip" style={{ position: 'absolute', zIndex: 5, top: 21, left: -8, width: 230, padding: '9px 10px', borderRadius: 7, background: '#1f2937', color: '#fff', fontSize: 12, fontWeight: 400, lineHeight: 1.45, boxShadow: '0 4px 12px rgba(0,0,0,.2)' }}>{children}</span>}
    </span>
  );
}

function Input({ label, help, value, onChange, disabled = false, containerStyle, type = 'text' }) {
  return (
    <label style={{ display: 'block', marginBottom: 14, ...containerStyle }}>
      <div style={{ fontSize: 13, color: '#555', marginBottom: 6 }}>
        {label}{help && <HelpTip>{help}</HelpTip>}
      </div>

      <input
        type={type}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange?.(e.target.value)}
        style={{
          width: '100%',
          boxSizing: 'border-box',
          padding: '9px 11px',
          border: '1px solid #d8d8d8',
          borderRadius: 7,
          background: disabled ? '#f7f7f7' : '#fff',
        }}
      />
    </label>
  );
}

function BuildStatusOverview({ buildSources, schema, schemaError, schemaLoading, sourceId, sourceType, sourcePath, googleSheetsConfig, postgresConfig, httpJsonConfig, knowledgeName, sources, selectedTables, entities, validation }) {
  let overviewSources = buildSources.length
    ? buildSources
    : schema
      ? [{
          id: sourceId || 'adhoc',
          name: sources.find((item) => item.id === sourceId)?.name || sourcePath.split('/').pop() || knowledgeName,
          type: sourceType,
          status: 'ready',
          schema,
        }]
      : [];
  const activeSource = sources.find((item) => item.id === sourceId);
  if (activeSource && !overviewSources.some((item) => item.id === sourceId)) {
    overviewSources = [...overviewSources, {
      id: activeSource.id,
      name: activeSource.name,
      type: activeSource.source_type,
      status: schemaError ? 'error' : 'pending',
      error: schemaError || '',
      schema: null,
    }];
  }
  if (schemaLoading && sourceId && overviewSources.some((item) => item.id === sourceId)) {
    overviewSources = overviewSources.map((item) => item.id === sourceId ? { ...item, status: 'loading' } : item);
  }
  if (!sourceId && (schemaError || schemaLoading)) {
    overviewSources = [...overviewSources, {
      id: `draft-${sourceType}`,
      name: sourceType === 'http_json' ? httpJsonConfig.name || httpJsonConfig.base_url || knowledgeName : sourceType === 'google_sheets' ? googleSheetsConfig.spreadsheet_id || knowledgeName : sourceType === 'postgresql' ? postgresConfig.database || knowledgeName : sourcePath.split('/').pop() || knowledgeName,
      type: sourceType,
      status: schemaLoading ? 'loading' : 'error',
      error: schemaError || '',
      schema: null,
    }];
  }
  const tables = overviewSources.flatMap((source) => (source.schema?.tables || []).map((table) => ({
    ...table,
    sourceId: source.id,
    sourceName: source.name,
    sourceStatus: source.status,
  })));
  const selectedCount = tables.filter((table) => selectedTables.includes(mappingKey({ sourceId: table.sourceId, sourceTable: table.name }))).length;
  const entityKeys = new Set(entities.map(mappingKey));
  const mappedCount = tables.filter((table) => {
    const key = mappingKey({ sourceId: table.sourceId, sourceTable: table.name });
    return selectedTables.includes(key) && entityKeys.has(key);
  }).length;
  const connectedCount = overviewSources.filter((source) => source.status === 'ready').length;
  const failedCount = overviewSources.filter((source) => source.status === 'error').length;
  const pendingCount = overviewSources.filter((source) => source.status === 'pending').length;
  const loadingCount = overviewSources.filter((source) => source.status === 'loading').length;
  const sourceTypeLabel = (type) => ({
    postgresql: 'PostgreSQL 資料庫',
    google_sheets: 'Google 試算表',
    http_json: 'HTTP JSON API',
    sqlite: 'SQLite 資料庫',
    uploaded_file: '上傳檔案',
    prepared_dataset: '整理資料集',
  }[type] || type || '資料來源');

  if (!overviewSources.length) return null;

  const metricStyle = { minWidth: 120, padding: '8px 12px', borderRadius: 8, background: 'var(--surface-subtle, #f8fafc)' };
  const statusStyle = (tone) => ({
    display: 'inline-flex',
    alignItems: 'center',
    borderRadius: 6,
    padding: '2px 8px',
    color: tone === 'danger' ? 'var(--danger, #b42318)' : tone === 'success' ? 'var(--success, #16734a)' : 'var(--muted, #617389)',
    background: tone === 'danger' ? '#fef3f2' : tone === 'success' ? '#ecfdf3' : '#f2f4f7',
    fontSize: 12,
    fontWeight: 600,
  });

  return (
    <section aria-label="本次資料來源與表格狀態" aria-live="polite" style={{ marginBottom: 18, padding: 14, border: '1px solid var(--border, #e0e7ef)', borderRadius: 12, background: 'var(--surface, #fff)' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
        <strong>本次資料狀態</strong>
        {failedCount > 0 && <span style={{ color: 'var(--danger, #b42318)', fontSize: 13 }}>{failedCount} 個來源需要處理</span>}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
        <div style={metricStyle}><div style={{ color: 'var(--muted, #617389)', fontSize: 12 }}>來源狀態</div><strong>{connectedCount}/{overviewSources.length} 可用</strong>{loadingCount > 0 && <small style={{ display: 'block', color: 'var(--muted, #617389)' }}>{loadingCount} 個讀取中</small>}{pendingCount > 0 && <small style={{ display: 'block', color: 'var(--muted, #617389)' }}>{pendingCount} 個待檢查</small>}</div>
        <div style={metricStyle}><div style={{ color: 'var(--muted, #617389)', fontSize: 12 }}>已選取資料表</div><strong>{selectedCount}/{tables.length}</strong></div>
        <div style={metricStyle}><div style={{ color: 'var(--muted, #617389)', fontSize: 12 }}>Mapping 草稿</div><strong>{mappedCount}/{selectedCount}</strong></div>
        <div style={metricStyle}><div style={{ color: 'var(--muted, #617389)', fontSize: 12 }}>模型驗證</div><strong style={{ color: validation ? (validation.valid ? 'var(--success, #16734a)' : 'var(--danger, #b42318)') : 'inherit' }}>{validation ? (validation.valid ? '通過' : `需修正 · ${validation.errors?.length || 0} 項`) : '尚未檢查'}</strong></div>
      </div>
      <details style={{ marginTop: 10 }}>
        <summary style={{ cursor: 'pointer', color: 'var(--accent, #1769aa)', fontSize: 13, fontWeight: 600 }}>查看來源與資料表明細</summary>
        <div style={{ maxHeight: 300, overflowY: 'auto', marginTop: 10, display: 'grid', gap: 10 }}>
          {overviewSources.map((source) => {
            const sourceTables = tables.filter((table) => table.sourceId === source.id);
            const failed = source.status === 'error';
            return (
              <section key={source.id} style={{ padding: 12, borderRadius: 8, background: 'var(--surface-subtle, #f8fafc)' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <div><strong>{source.name}</strong><span style={{ marginLeft: 8, color: 'var(--muted, #617389)', fontSize: 12 }}>{sourceTypeLabel(source.type)}</span></div>
                  <span style={statusStyle(failed ? 'danger' : source.status === 'ready' ? 'success' : 'muted')}>{failed ? '讀取失敗' : source.status === 'ready' ? `${source.type === 'uploaded_file' ? '檔案已讀取' : '來源可讀取'} · ${sourceTables.length} 張表` : source.status === 'loading' ? '讀取中…' : '待檢查'}</span>
                </div>
                {failed && <div role="alert" style={{ marginTop: 6, color: 'var(--danger, #b42318)', fontSize: 13 }}>{source.error || '請回到來源設定重新驗證。'}</div>}
                {sourceTables.length > 0 && <div style={{ display: 'grid', gap: 5, marginTop: 8 }}>
                  {sourceTables.map((table) => {
                    const key = mappingKey({ sourceId: table.sourceId, sourceTable: table.name });
                    const selected = selectedTables.includes(key);
                    const hasMapping = entityKeys.has(key);
                    const mappedEntity = entities.find((entity) => mappingKey(entity) === key);
                    const wasValidated = mappedEntity && validation?.checked_entities?.includes(mappedEntity.entity);
                    const validationFailed = wasValidated && !validation.valid;
                    const status = !selected ? '未納入' : validationFailed ? '驗證未通過' : wasValidated ? '驗證通過' : hasMapping ? 'Mapping 草稿已建立' : '待設定 Mapping';
                    return <div key={key} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, padding: '5px 0', borderTop: '1px solid var(--border, #e0e7ef)', fontSize: 13 }}>
                      <span>{table.name}<span style={{ marginLeft: 8, color: 'var(--muted, #617389)', fontSize: 12 }}>{Number.isFinite(table.row_count) ? `${table.row_count} 筆` : ''}</span></span>
                      <span style={statusStyle(validationFailed ? 'danger' : wasValidated ? 'success' : 'muted')}>{status}</span>
                    </div>;
                  })}
                </div>}
                {!failed && sourceTables.length === 0 && <div style={{ marginTop: 6, color: 'var(--muted, #617389)', fontSize: 13 }}>{source.status === 'ready' ? '本次沒有選取資料表。' : '資料表清單尚未載入。'}</div>}
              </section>
            );
          })}
        </div>
      </details>
    </section>
  );
}

export default function BuildPage({ projectId: fixedProjectId, initialSourceId = null }) {
  const navigate = useNavigate();
  const [restoredDraft] = useState(() => readBuildDraft(fixedProjectId));
  const [hasRestoredDraft, setHasRestoredDraft] = useState(Boolean(restoredDraft) && !initialSourceId && restoredDraft?.origin !== 'data_import_batch');
  const [step, setStep] = useState(initialSourceId ? 0 : restoredDraft?.step ?? 0);

  const [knowledgeName, setKnowledgeName] = useState(restoredDraft?.knowledgeName || '未命名知識圖譜');
  const [sourceType, setSourceType] = useState(restoredDraft?.sourceType || 'sqlite');
  const [sourcePath, setSourcePath] = useState(restoredDraft?.sourcePath || '');
  const [postgresConfig, setPostgresConfig] = useState({ host: '', port: '5432', database: '', username: '', credential_ref: '', password: '', ...(restoredDraft?.postgresConfig || {}) });
  const [googleSheetsConfig, setGoogleSheetsConfig] = useState(() => ({ spreadsheet_id: '', credential_ref: '', ...(restoredDraft?.googleSheetsConfig || {}), service_account_json: '' }));
  const [httpJsonConfig, setHttpJsonConfig] = useState(() => ({
    name: '', base_url: '', auth_type: 'none', api_key_header: 'X-API-Key', api_token: '', api_username: '', api_password: '',
    resources_json: JSON.stringify([{ name: 'records', path: '/v1/records', records_path: 'data', pagination: { type: 'auto', page_size: 50, max_pages: 100 }, params: {}, filter_params: {}, api_parameters: [] }], null, 2),
    ...(restoredDraft?.httpJsonConfig || {}),
  }));
  const [sourceId, setSourceId] = useState(initialSourceId || restoredDraft?.sourceId || null);
  const [sources, setSources] = useState([]);
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectId] = useState(fixedProjectId || restoredDraft?.projectId || null);
  const [sourceSaving, setSourceSaving] = useState(false);
  const [httpOpenApiOperations, setHttpOpenApiOperations] = useState([]);
  const [httpOpenApiPath, setHttpOpenApiPath] = useState('');
  const [schema, setSchema] = useState(initialSourceId ? null : restoredDraft?.schema || null);
  const [buildSources, setBuildSources] = useState(initialSourceId ? [] : restoredDraft?.buildSources || []);
  const [schemaLoading, setSchemaLoading] = useState(false);
  const [schemaError, setSchemaError] = useState(null);
  const [generatingDescriptionEntity, setGeneratingDescriptionEntity] = useState('');
  const [vocabularyRecommendationBusy, setVocabularyRecommendationBusy] = useState(false);
  const [vocabularyRecommendationMessage, setVocabularyRecommendationMessage] = useState('');

  const [selectedTables, setSelectedTables] = useState(initialSourceId ? [] : restoredSelectionKeys(restoredDraft));
  const [entities, setEntities] = useState(initialSourceId ? [] : restoredDraft?.entities || []);
  const [existingMappings, setExistingMappings] = useState([]);
  const [mappingTemplates, setMappingTemplates] = useState([]);
  const [selectedTemplateId, setSelectedTemplateId] = useState(restoredDraft?.selectedTemplateId || '');

  useEffect(() => {
    if (!fixedProjectId || typeof window === 'undefined') return;
    const draft = {
      projectId: fixedProjectId,
      step,
      knowledgeName,
      sourceType,
      sourcePath,
      sourceId,
      // Never persist a raw database password in browser storage.
      postgresConfig: { host: postgresConfig.host, port: postgresConfig.port, database: postgresConfig.database, username: postgresConfig.username, credential_ref: postgresConfig.credential_ref },
      googleSheetsConfig: { spreadsheet_id: googleSheetsConfig.spreadsheet_id, credential_ref: googleSheetsConfig.credential_ref },
      httpJsonConfig: { name: httpJsonConfig.name, base_url: httpJsonConfig.base_url, auth_type: httpJsonConfig.auth_type, api_key_header: httpJsonConfig.api_key_header, resources_json: httpJsonConfig.resources_json },
      schema,
      buildSources,
      selectedTables,
      entities,
      selectedTemplateId,
    };
    try {
      window.sessionStorage.setItem(`sogavkg:builder-draft:${fixedProjectId}`, JSON.stringify(draft));
    } catch {
      // The current page remains usable if browser storage is unavailable.
    }
  }, [fixedProjectId, step, knowledgeName, sourceType, sourcePath, sourceId, postgresConfig, googleSheetsConfig, httpJsonConfig.name, httpJsonConfig.base_url, httpJsonConfig.auth_type, httpJsonConfig.api_key_header, httpJsonConfig.resources_json, schema, buildSources, selectedTables, entities, selectedTemplateId]);

  const [jobId, setJobId] = useState(null);
  const [job, setJob] = useState(null);
  const [buildError, setBuildError] = useState(null);
  const [validation, setValidation] = useState(null);
  const [preview, setPreview] = useState(null);
  const [publishing, setPublishing] = useState(false);
  const [saveToResourceLibrary, setSaveToResourceLibrary] = useState(false);
  const [resourceVisibilityScope, setResourceVisibilityScope] = useState('private');
  const [resourceSaveError, setResourceSaveError] = useState('');
  const publishLock = useRef(false);

  async function savePublishedResource() {
    if (!fixedProjectId) return;
    const response = await authenticatedFetch(apiUrl('/resource-library/from-project'), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ project_id: fixedProjectId, name: knowledgeName.trim() || '未命名資料模型', visibility_scope: resourceVisibilityScope, ...(resourceVisibilityScope === 'project' ? { visibility_project_id: fixedProjectId } : {}) }),
    });
    if (!response.ok) {
      const body = await response.json().catch(() => null);
      throw new Error(formatApiError(body, response.status, response.headers.get('content-type') || ''));
    }
    setResourceSaveError('');
    window.sessionStorage.removeItem(`sogavkg:builder-draft:${fixedProjectId}`);
    navigate(`/projects/${fixedProjectId}/graph`);
  }

  useEffect(() => {
    authenticatedFetch(apiUrl('/builder/projects'))
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data) => setProjects(data.projects))
      .catch(() => setProjects([]));
  }, []);

  useEffect(() => {
    authenticatedFetch(apiUrl('/builder/templates'))
      .then((response) => response.ok ? response.json() : Promise.reject(new Error('無法載入 Mapping 範本')))
      .then((data) => setMappingTemplates(data.templates || []))
      .catch(() => setMappingTemplates([]));
  }, []);

  useEffect(() => {
    if (!projectId) {
      setSources([]);
      return;
    }
    authenticatedFetch(apiUrl(`/builder/sources?project_id=${encodeURIComponent(projectId)}`))
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data) => setSources(data.sources))
      .catch(() => setSources([]));
  }, [projectId]);

  async function importHttpOpenApi(file) {
    if (!file) return;
    setSchemaError(null);
    try {
      if (file.size > 1_000_000) throw new Error('OpenAPI 規格需小於 1 MB。');
      const specText = await file.text();
      const response = await authenticatedFetch(apiUrl('/builder/source/http-json/openapi-preview'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ project_id: projectId, spec_text: specText }),
      });
      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(formatApiError(body, response.status, response.headers.get('content-type') || ''));
      }
      const result = await response.json();
      setHttpOpenApiOperations(result.operations || []);
      setHttpOpenApiPath('');
      if (!result.operations?.length) setSchemaError('規格中沒有可快速加入的 GET 端點；含必填 Path Parameter 的端點請手動設定。');
    } catch (error) { setSchemaError(error.message || '無法讀取 OpenAPI 規格。'); }
  }

  function addHttpOpenApiResource() {
    const operation = httpOpenApiOperations.find((item) => item.path === httpOpenApiPath);
    if (!operation) return;
    try {
      const resources = JSON.parse(httpJsonConfig.resources_json || '[]');
      const tail = operation.path.split('/').filter(Boolean).pop() || 'records';
      const name = (operation.operation_id || tail).replace(/[^\p{L}\p{N}_-]+/gu, '_').slice(0, 80) || `resource_${resources.length + 1}`;
      const itemOperation = httpOpenApiOperations.find((candidate) => candidate.can_list === false
        && candidate.path.replace(/\/\{[^/]+\}$/, '') === operation.path
        && (candidate.path_parameters || []).length === 1);
      const itemParameter = itemOperation?.path_parameters?.[0]?.name;
      const apiParameters = [
        ...(operation.query_parameters || []),
        ...(itemOperation?.path_parameters || []),
      ].map(({ name: parameterName, in: location }) => ({ name: parameterName, in: location }));
      resources.push({
        name, path: operation.path, records_path: '',
        pagination: { type: 'auto', page_size: 50, max_pages: 100 },
        params: {}, filter_params: {}, api_parameters,
        ...(itemOperation && itemParameter ? { lookup: { path: itemOperation.path, parameter: itemParameter, column: itemParameter } } : {}),
      });
      setHttpJsonConfig((current) => ({ ...current, resources_json: JSON.stringify(resources, null, 2) }));
      setHttpOpenApiPath('');
      setSchemaError(null);
    } catch (error) { setSchemaError(`API 資源 JSON 格式錯誤：${error.message}`); }
  }

  useEffect(() => {
    if (!initialSourceId || !sources.length) return;
    const importedSource = sources.find((item) => item.id === initialSourceId);
    if (!importedSource) return;
    setSourceId(importedSource.id);
    setSourceType(importedSource.source_type);
    setSourcePath(importedSource.config.path || '');
    if (importedSource.source_type === 'http_json') setHttpJsonConfig({ name: importedSource.name, base_url: importedSource.config.base_url || '', auth_type: importedSource.config.auth_type || 'none', api_key_header: importedSource.config.api_key_header || 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify(importedSource.config.resources || [], null, 2) });
  }, [initialSourceId, sources]);

  useEffect(() => {
    if (!projectId) {
      setExistingMappings([]);
      return;
    }
    authenticatedFetch(apiUrl(`/builder/mappings?project_id=${encodeURIComponent(projectId)}`))
      .then((res) => (res.ok ? res.json() : Promise.reject(new Error(`HTTP ${res.status}`))))
      .then((data) => setExistingMappings(data.mappings || []))
      .catch(() => setExistingMappings([]));
  }, [projectId]);

  async function saveSourceProfile() {
    if (sourceType === 'sqlite' && !sourcePath.trim()) {
      setSchemaError('請先輸入 SQLite Path 才能儲存資料來源。');
      return;
    }
    setSourceSaving(true);
    setSchemaError(null);
    try {
      const httpConfig = sourceType === 'http_json' ? {
        base_url: httpJsonConfig.base_url.trim(),
        auth_type: httpJsonConfig.auth_type,
        api_key_header: httpJsonConfig.api_key_header.trim() || 'X-API-Key',
        resources: JSON.parse(httpJsonConfig.resources_json || '[]'),
        ...((httpJsonConfig.auth_type === 'bearer' && httpJsonConfig.api_token) ? { api_credential: { token: httpJsonConfig.api_token } } : {}),
        ...((httpJsonConfig.auth_type === 'api_key' && httpJsonConfig.api_token) ? { api_credential: { api_key: httpJsonConfig.api_token } } : {}),
        ...((httpJsonConfig.auth_type === 'basic' && (httpJsonConfig.api_username || httpJsonConfig.api_password)) ? { api_credential: { username: httpJsonConfig.api_username, password: httpJsonConfig.api_password } } : {}),
      } : null;
      const res = await authenticatedFetch(apiUrl('/builder/sources'), {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          source_id: sourceId,
          name: sources.find((item) => item.id === sourceId)?.name || (sourceType === 'http_json' ? (httpJsonConfig.name.trim() || 'HTTP JSON API') : sourceType === 'postgresql' ? (postgresConfig.database || 'PostgreSQL 資料庫') : sourceType === 'google_sheets' ? (googleSheetsConfig.spreadsheet_id || 'Google 試算表') : sourceType === 'sqlite' ? (sourcePath.split('/').pop() || 'SQLite 資料庫') : (knowledgeName.trim() || '資料來源')),
          project_id: projectId,
          source_type: sourceType,
          config: sourceType === 'sqlite' ? { path: sourcePath } : sourceType === 'postgresql' ? { ...postgresConfig, port: Number(postgresConfig.port) } : sourceType === 'http_json' ? httpConfig : { ...googleSheetsConfig },
        }),
      });
      if (!res.ok) { const body = await res.json().catch(() => null); throw new Error(formatApiError(body, res.status, res.headers.get('content-type') || '')); }
      const source = await res.json();
      if (sourceType === 'google_sheets' && !source.credential_configured) {
        throw new Error('後端已收到來源設定，但沒有確認到可用的 Google 憑證。請重新選取 Service Account JSON，或確認 credential_ref 指向已載入的後端環境變數，再儲存一次。');
      }
      setSources((items) => [source, ...items.filter((item) => item.id !== source.id)]);
      setSourceId(source.id);
      setPostgresConfig((current) => ({ ...current, password: '' }));
      setGoogleSheetsConfig((current) => ({ ...current, service_account_json: '' }));
      setHttpJsonConfig((current) => ({ ...current, api_token: '', api_username: '', api_password: '' }));
      if (source.source_type === 'sqlite') setSourcePath(source.config.path);
      return source;
    } catch (err) {
      setSchemaError(err.message);
      return null;
    } finally {
      setSourceSaving(false);
    }
  }

  function clearBuildDraft() {
    if (fixedProjectId && typeof window !== 'undefined') {
      window.sessionStorage.removeItem(`sogavkg:builder-draft:${fixedProjectId}`);
    }
    setHasRestoredDraft(false);
    setStep(0);
    setKnowledgeName('未命名知識圖譜');
    setSourceType('sqlite');
    setSourcePath('');
    setPostgresConfig({ host: '', port: '5432', database: '', username: '', credential_ref: '', password: '' });
    setGoogleSheetsConfig({ spreadsheet_id: '', credential_ref: '', service_account_json: '' });
    setHttpJsonConfig({ name: '', base_url: '', auth_type: 'none', api_key_header: 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify([{ name: 'records', path: '/v1/records', records_path: 'data', pagination: { type: 'auto', page_size: 50, max_pages: 100 }, params: {}, filter_params: {}, api_parameters: [] }], null, 2) });
    setSourceId(null);
    setSchema(null);
    setBuildSources([]);
    setSelectedTables([]);
    setEntities([]);
    setSelectedTemplateId('');
  }

    async function loadSchema() {
    setSchemaLoading(true);
    setSchemaError(null);
    let resolvedSource = sourceId ? sources.find((item) => item.id === sourceId) : null;
    let currentSourceId = sourceId;

    try {
        if (!sourceId || ['sqlite', 'postgresql', 'google_sheets', 'http_json'].includes(sourceType)) {
          resolvedSource = await saveSourceProfile();
          if (!resolvedSource) return;
        }
        currentSourceId = resolvedSource?.id || sourceId;
        const res = await authenticatedFetch(
        apiUrl(currentSourceId ? `/builder/sources/${encodeURIComponent(currentSourceId)}/schema?project_id=${encodeURIComponent(projectId)}` : '/builder/source/schema'),
        {
            method: 'POST',
            headers: {
            'Content-Type': 'application/json',
            },
            body: JSON.stringify({
            source_type: sourceType,
            project_id: projectId,
            path: sourceType === 'sqlite' ? sourcePath : null,
            config: sourceType === 'postgresql' ? { ...postgresConfig, port: Number(postgresConfig.port) } : sourceType === 'google_sheets' ? { ...googleSheetsConfig } : {},
            }),
        }
        );

        if (!res.ok) {
        const text = await res.text();
        let body = null;
        try { body = text ? JSON.parse(text) : null; } catch { body = null; }
        throw new Error(formatApiError(body, res.status, res.headers.get('content-type') || ''));
        }

        const data = await res.json();

        setSchema(data);
        setBuildSources((items) => [...items.filter((item) => item.id !== currentSourceId), { id: currentSourceId, name: resolvedSource?.name || knowledgeName, type: sourceType, status: 'ready', schema: data }]);
        let relationMappings = existingMappings;
        if (!relationMappings.length && projectId) {
          const mappingResponse = await authenticatedFetch(apiUrl(`/builder/mappings?project_id=${encodeURIComponent(projectId)}`));
          if (mappingResponse.ok) {
            relationMappings = (await mappingResponse.json()).mappings || [];
            setExistingMappings(relationMappings);
          }
        }

        const autoEntities = data.tables.map(
        (table) => {
            const primaryKey =
            table.columns.find(
                (column) => column.primary_key
            )?.name || 'id';

            return {
            entity: toPascalCase(table.name),
            label: table.name,
            sourceType: sourceType,
            sourceId: currentSourceId,
            sourceTable: table.name,
            nodeLabel: toPascalCase(table.name),
            displayProperty: '',
            primaryKey,

            properties: table.columns.map(
                (column) => ({
                column: column.name,
                property: column.name,
                type: mapColumnType(column.type),
                primaryKey: column.primary_key,
                })
            ),

            relations: table.foreign_keys.map(
                (fk) => ({
                name: fk.column.replace(
                    /_id$/i,
                    ''
                ),

                label: fk.column,

                relationshipType:
                    `HAS_${fk.target_table
                    .toUpperCase()
                    .replace(/[^A-Z0-9]/g, '_')}`,

                foreignKey: fk.column,

                targetEntity:
                    toPascalCase(
                    fk.target_table
                    ),

                targetKey:
                    fk.target_column || 'id',

                displayProperty: 'name',
                })
            ),
            };
        }
        );

        // Reconnecting a saved source must not overwrite its semantic names
        // and relations with newly inferred table defaults.
        const restored = autoEntities.map((entity) => {
          const mapping = relationMappings.find((item) => item.ingestion?.source_table === entity.sourceTable
            && item.ingestion?.source_id === currentSourceId);
          if (!mapping) return entity;
          return {
            ...entity, entity: mapping.entity, label: mapping.label || mapping.entity,
            description: mapping.description || entity.description || '',
            nodeLabel: mapping.source?.node_label || mapping.entity,
            displayProperty: mapping.display_property || '',
            primaryKey: mapping.ingestion?.primary_key || entity.primaryKey,
            properties: Object.entries(mapping.properties || {}).map(([property, definition]) => ({ ...definition, vocabularyIndex: !!definition.vocabulary_index, property, column: definition.column })),
            relations: Object.entries(mapping.relations || {}).map(([name, definition]) => ({
              name, label: definition.label || name, relationshipType: definition.relationship_type || name.toUpperCase(),
              foreignKey: definition.ingestion?.foreign_key, targetKey: definition.ingestion?.target_key,
              targetEntity: definition.target?.entity, displayProperty: definition.display?.property || '',
            })),
          };
        });
        const selectedSourceProfile = resolvedSource || sources.find((item) => item.id === currentSourceId);
        const confirmedIntents = selectedSourceProfile?.config?.relation_intents || [];
        const restoredWithIntents = restored.map((entity) => {
          const entityIntents = confirmedIntents.filter((intent) => intent.source_table === entity.sourceTable);
          const relations = [...(entity.relations || [])];
          const unresolvedIntents = [];
          for (const intent of entityIntents) {
            const targetMappings = relationMappings.filter((mapping) => mapping.ingestion?.source_table === intent.target_table);
            const targetMapping = relationMappings.find((mapping) => mapping.entity === intent.target_entity)
              || targetMappings.find((mapping) => mapping.ingestion?.source_id === intent.target_source_id);
            if (!targetMapping) {
              unresolvedIntents.push(intent);
              continue;
            }
            if (!entity.properties.some((property) => property.column === intent.foreign_key)) {
              unresolvedIntents.push(intent);
              continue;
            }
            const targetDisplay = Object.entries(targetMapping.properties || {}).find(([, definition]) => definition.column === intent.target_key)?.[0]
              || Object.keys(targetMapping.properties || {})[0] || intent.target_key;
            const exists = relations.some((relation) => relation.foreignKey === intent.foreign_key && relation.targetEntity === targetMapping.entity && relation.targetKey === intent.target_key);
            if (!exists) {
              const suffix = targetMapping.entity.toLowerCase().replace(/[^a-z0-9]+/g, '_').replace(/^_|_$/g, '');
              const baseName = `${intent.foreign_key.replace(/[^A-Za-z0-9]+/g, '_').toLowerCase()}_to_${suffix}`;
              relations.push({
                name: baseName, label: `${intent.target_table}（導入確認）`, relationshipType: `RELATED_TO_${suffix.toUpperCase()}`,
                foreignKey: intent.foreign_key, targetEntity: targetMapping.entity, targetKey: intent.target_key, displayProperty: targetDisplay,
                importConfirmed: true,
              });
            }
          }
          return { ...entity, relations, relationIntents: unresolvedIntents };
        });
        setEntities((current) => {
          const previous = new Map(current.map((item) => [mappingKey(item), item]));
          const retained = current.filter((item) => item.sourceId !== currentSourceId);
          const names = new Set(retained.map((item) => item.entity));
          const added = restoredWithIntents.map((item) => {
            const old = previous.get(mappingKey(item));
            if (old) { names.add(old.entity); return old; }
            let name = item.entity;
            let suffix = 2;
            while (names.has(name) || relationMappings.some((mapping) => mapping.entity === name && mapping.ingestion?.source_id !== currentSourceId)) name = `${item.entity}_${suffix++}`;
            names.add(name);
            return { ...item, entity: name, nodeLabel: name };
          });
          return [...retained, ...added];
        });
        if (!buildSources.some((item) => item.id === currentSourceId)) setSelectedTables((current) => [...new Set([...current, ...restoredWithIntents.map(mappingKey)])]);

    } catch (err) {
        setSchemaError(err.message);
        setSchema(null);
        if (currentSourceId) {
          setBuildSources((items) => [...items.filter((item) => item.id !== currentSourceId), { id: currentSourceId, name: resolvedSource?.name || knowledgeName, type: sourceType, status: 'error', error: err.message, schema: null }]);
          setSelectedTables((current) => current.filter((key) => !key.startsWith(`${currentSourceId}::`)));
        }
    } finally {
        setSchemaLoading(false);
    }
    }
  
    useEffect(() => {
    if (!jobId) return;

    const timer = setInterval(async () => {
        try {
        const res = await authenticatedFetch(
            apiUrl(`/builder/build/${jobId}`)
        );

        if (!res.ok) {
            const text = await res.text();

            throw new Error(
            text || `HTTP ${res.status}`
            );
        }

        const result = await res.json();

        setJob(result);

        if (
            result.status === 'done' ||
            result.status === 'failed'
        ) {
            clearInterval(timer);
            if (result.status === 'done' && fixedProjectId) {
              if (saveToResourceLibrary) {
                try {
                  await savePublishedResource();
                } catch (error) {
                  setResourceSaveError(`圖譜已發布，但保存至資源庫失敗：${error.message}`);
                  return;
                }
                return;
              }
              window.sessionStorage.removeItem(`sogavkg:builder-draft:${fixedProjectId}`);
              setHasRestoredDraft(false);
              navigate(`/projects/${fixedProjectId}/graph`);
            }
        }
        } catch (err) {
        setBuildError(err.message);

        clearInterval(timer);
        }
    }, 1200);

    return () => clearInterval(timer);
    }, [jobId, fixedProjectId, navigate, saveToResourceLibrary, resourceVisibilityScope, knowledgeName]);

async function recommendVocabularyFields() {
  const selected = entities.filter((entity) => selectedTables.includes(mappingKey(entity)));
  if (!selected.length) return;
  const tables = selected.map((entity) => ({ kind: 'source', source_id: entity.sourceId || sourceId, table: entity.sourceTable }));
  if (tables.some((item) => !item.source_id)) {
    setVocabularyRecommendationMessage('請先儲存並驗證資料來源，再產生詞彙欄位建議。');
    return;
  }
  setVocabularyRecommendationBusy(true);
  setVocabularyRecommendationMessage('AI 正在參照本次選取的資料表與既有 Mapping 分析詞彙欄位…');
  try {
    const results = [];
    for (let offset = 0; offset < tables.length; offset += 20) {
      const response = await authenticatedFetch(apiUrl(`/builder/projects/${encodeURIComponent(projectId)}/data-preflight/batch`), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ tables: tables.slice(offset, offset + 20), include_samples: false }),
      });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(formatApiError(body, response.status));
      results.push(...(body.results || []));
    }
    const suggestions = new Map(results.map((item) => [`${item.source?.id}::${item.source?.table || item.profile?.table}`, item.suggestions?.mapping?.field_mappings || []]));
    const next = structuredClone(entities);
    let recommended = 0;
    next.forEach((entity) => {
      if (!selectedTables.includes(mappingKey(entity))) return;
      const sourceKey = `${entity.sourceId || sourceId}::${entity.sourceTable}`;
      const fields = new Map((suggestions.get(sourceKey) || []).map((field) => [field.source_column, field]));
      entity.properties = entity.properties.map((property) => {
        const field = fields.get(property.column);
        if (!field) return property;
        const enabled = !!field.vocabulary_index_suggested;
        if (enabled) recommended += 1;
        return { ...property, vocabularyIndex: enabled, vocabularyReason: field.vocabulary_reason || '' };
      });
    });
    setEntities(next);
    setVocabularyRecommendationMessage(`已完成建議：${recommended} 個欄位已勾選。請逐表確認，可自行取消或增加。`);
  } catch (error) {
    setVocabularyRecommendationMessage(`無法產生詞彙欄位建議：${error.message}`);
  } finally {
    setVocabularyRecommendationBusy(false);
  }
}

async function startBuild() {
  if (publishLock.current) return;
  publishLock.current = true;
  setPublishing(true);
  setBuildError(null);
  setValidation(null);
  setPreview(null);
  setJob(null);
  setJobId(null);

  try {
    // SQLite may be used once with an ad-hoc file path. Other adapters need a
    // durable source profile so validation, preview, and graph projection can
    // reopen the connection after this browser session.
    let activeSourceId = entities.find((entity) => selectedTables.includes(mappingKey(entity)))?.sourceId || sourceId;
    if (!activeSourceId && sourceType !== 'sqlite') {
      const savedSource = await saveSourceProfile();
      if (!savedSource) throw new Error('無法儲存資料來源，請確認連線設定後再發布。');
      activeSourceId = savedSource.id;
    }

    const selectedEntities = entities.filter(
      (entity) => selectedTables.includes(mappingKey(entity))
    );

    if (selectedEntities.length === 0) {
      throw new Error('沒有選擇任何資料表');
    }
    for (const entity of selectedEntities) {
      for (const relation of entity.relations || []) {
        if (!relation.foreignKey?.trim()) {
          throw new Error(`「${entity.label || entity.entity}」的關係「${relation.label || relation.name}」尚未選擇來源欄位。請在「確認資料關係」填入用來連結目標資料的欄位，或刪除此關係。`);
        }
        if (!relation.targetEntity || !relation.targetKey?.trim()) {
          throw new Error(`「${entity.label || entity.entity}」的關係「${relation.label || relation.name}」尚未完成目標資料類型或唯一編號欄位。`);
        }
      }
    }

    // Mapping 必須在驗證與預覽之前儲存；並以本次選取的資料表完整
    // 取代舊 draft，避免切換資料來源後留下過期的 table Mapping。
    const mappings = selectedEntities.map((entity) => ({
        project_id: projectId,
        entity: entity.entity,
        label: entity.label,
        description: entity.description || '',
        source: { node_label: entity.nodeLabel },
        ...(entity.displayProperty ? { display_property: entity.displayProperty } : {}),
        ingestion: {
          source_type: entity.sourceType,
          source_table: entity.sourceTable,
          primary_key: entity.primaryKey,
          ...(entity.sourceId || activeSourceId ? { source_id: entity.sourceId || activeSourceId } : {}),
        },
        properties: Object.fromEntries(entity.properties.map((property) => [
          property.property,
          { column: property.column, type: property.type, ...(property.label ? { label: property.label } : {}),
            ...(property.searchable !== undefined ? { searchable: property.searchable } : {}),
            ...(property.fulltext !== undefined ? { fulltext: property.fulltext } : {}),
            vocabulary_index: !!property.vocabularyIndex },
        ])),
        relations: Object.fromEntries((entity.relations || []).map((relation) => [
          relation.name,
          {
            label: relation.label,
            relationship_type: relation.relationshipType,
            ingestion: {
              foreign_key: relation.foreignKey,
              target_key: relation.targetKey,
            },
            target: { entity: relation.targetEntity },
            display: { property: relation.displayProperty },
          },
        ])),
      }));
    if (new Set(selectedEntities.map((entity) => entity.entity)).size !== selectedEntities.length) throw new Error('資料類型代號重複，請為各資料表指定不同代號。');
    const mappingRes = await authenticatedFetch(apiUrl('/builder/mappings'), {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, mappings }),
    });

    if (!mappingRes.ok) {
      throw new Error(`儲存 Mapping 失敗：${await mappingRes.text() || `HTTP ${mappingRes.status}`}`);
    }

    const validationRes = await authenticatedFetch(apiUrl(`/builder/projects/${projectId}/validate-mappings`), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_path: sourcePath || null, source_id: activeSourceId, project_id: projectId, validation_scope: 'affected', entity_names: selectedEntities.map((entity) => entity.entity) }),
    });
    if (!validationRes.ok) {
      throw new Error(await validationRes.text() || `驗證 Mapping 失敗（HTTP ${validationRes.status}）`);
    }
    const validationResult = await validationRes.json();
    setValidation(validationResult);
    if (!validationRes.ok || !validationResult.valid) {
      throw new Error('Mapping 驗證失敗，請先修正錯誤。');
    }
    const previewRes = await authenticatedFetch(apiUrl(`/builder/projects/${projectId}/build-preview`), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_path: sourcePath || null, source_id: activeSourceId, project_id: projectId, validation_scope: 'affected', entity_names: selectedEntities.map((entity) => entity.entity) }),
    });
    if (!previewRes.ok) throw new Error(await previewRes.text());
    const previewResult = await previewRes.json();
    setPreview(previewResult);
    if (!window.confirm(`預覽完成：將建立 ${previewResult.entities.reduce((sum, item) => sum + item.nodes, 0)} 個節點。是否繼續？`)) return;
    // ==========================================
    // 2. Start Build
    // ==========================================

    const buildRes = await authenticatedFetch(
      apiUrl('/builder/build'),
      {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          source_path: sourcePath || null,
          source_id: activeSourceId,
          project_id: projectId,
          validation_scope: 'affected',
          entity_names: selectedEntities.map((entity) => entity.entity),
        }),
      }
    );

    if (!buildRes.ok) {
      const text =
        await buildRes.text();

      throw new Error(
        text ||
        `HTTP ${buildRes.status}`
      );
    }

    const result =
      await buildRes.json();
    invalidateProjectView(projectId, { clearDraft: true });

    setJobId(
      result.job_id
    );

    setJob({
      status:
        result.status ||
        'pending',

      logs: [],
    });

  } catch (err) {
    setBuildError(
      err.message
    );
  } finally {
    publishLock.current = false;
    setPublishing(false);
  }
}

  function goToStep(nextStep) {
    if (nextStep !== 5) setValidation(null);
    setStep(nextStep);
  }

  function renderStep() {
    if (step === 0) {
    return (
        <>
        <Card title="基本設定">
            <Input
            label="這份資料模型的名稱"
            help="用來辨識這次建模工作；不會修改原始資料。"
            value={knowledgeName}
            onChange={setKnowledgeName}
            />

            {!fixedProjectId && <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: '#555' }}>
              專案
              <select value={projectId || ''} onChange={(event) => { setProjectId(event.target.value || null); setSourceId(null); }} style={{ display: 'block', width: '100%', marginTop: 6, padding: '9px 11px', border: '1px solid #d8d8d8', borderRadius: 7 }}>
                <option value="">請先選擇專案</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
              </select>
            </label>}
            {sources.length > 0 && (
              <label style={{ display: 'block', marginBottom: 18, fontSize: 13, color: '#555' }}>
                使用已儲存的資料來源
                <HelpTip>已儲存來源可重複用於這個專案。選取它會讓這次建立的資料模型綁定到該資料庫、試算表或 API。</HelpTip>
                <select value={sourceId || ''} onChange={(event) => {
                  const source = sources.find((item) => item.id === event.target.value);
                  setSourceId(source?.id || null);
                  setSchema(null);
                  setSchemaError(null);
                  if (!source) { setSourceType('sqlite'); return; }
                  setSourceType(source.source_type);
                  setSourcePath(source.config.path || '');
                  if (source.source_type === 'postgresql') setPostgresConfig({ host: source.config.host || '', port: String(source.config.port || 5432), database: source.config.database || '', username: source.config.username || '', credential_ref: source.config.credential_ref || '', password: '' });
                  if (source.source_type === 'google_sheets') setGoogleSheetsConfig({ spreadsheet_id: source.config.spreadsheet_id || '', credential_ref: source.config.credential_ref || '', service_account_json: '' });
                  if (source.source_type === 'http_json') setHttpJsonConfig({ name: source.name, base_url: source.config.base_url || '', auth_type: source.config.auth_type || 'none', api_key_header: source.config.api_key_header || 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify(source.config.resources || [], null, 2) });
                }} style={{ display: 'block', width: '100%', marginTop: 6, padding: '9px 11px', border: '1px solid #d8d8d8', borderRadius: 7 }}>
                  <option value="">新增或本次臨時使用資料來源</option>
                  {sources.filter((source) => source.active).map((source) => <option key={source.id} value={source.id}>{source.name}（{source.source_type === 'uploaded_file' ? '系統上傳檔' : source.source_type === 'prepared_dataset' ? '已整理資料集' : source.source_type === 'http_json' ? 'HTTP JSON API' : source.source_type}）</option>)}
                </select>
                <div style={{ marginTop: 5, color: '#667085', fontSize: 12 }}>選擇後按「連線並讀取結構」，再選擇要建模的資料表。</div>
              </label>
            )}

            {sourceType !== 'uploaded_file' && sourceType !== 'prepared_dataset' && <>
            <div
            style={{
                fontSize: 13,
                color: '#555',
                marginBottom: 8,
            }}
            >
            新增資料來源
            <HelpTip>只有在尚未選擇已儲存來源時需要設定。憑證不會儲存於 Mapping 或瀏覽器。</HelpTip>
            </div>

            <div
            style={{
                display: 'flex',
                gap: 12,
                marginBottom: 18,
                flexWrap: 'wrap',
            }}
            >
            {[
                'sqlite',
                'google_sheets',
                'postgresql',
                'http_json',
            ].map((type) => (
                <button
                key={type}
                onClick={() => { setSourceType(type); setSourceId(null); setSchema(null); setSchemaError(null); }}
                style={{
                    border:
                    sourceType === type
                        ? '1px solid #185fa5'
                        : '1px solid #ddd',

                    background:
                    sourceType === type
                        ? '#e6f1fb'
                        : '#fff',

                    color:
                    sourceType === type
                        ? '#185fa5'
                        : '#444',

                    borderRadius: 8,
                    padding: '9px 14px',
                    cursor: 'pointer',
                }}
                >
                {{ sqlite: 'SQLite 資料庫', google_sheets: 'Google 試算表', postgresql: 'PostgreSQL 資料庫', http_json: 'HTTP JSON API' }[type]}
                </button>
            ))}
            </div></>}

            {sourceType === 'uploaded_file' && <div className="notice" style={{ marginBottom: 18 }}>此來源是已確認的系統上傳檔。建置時會從專案暫存區讀取原始檔，並套用資料導入時確認的整理規則。</div>}
            {sourceType === 'prepared_dataset' && <div className="notice" style={{ marginBottom: 18 }}>此來源是資料導入時保存的整理資料集。建置會讀取已保存的資料與正式主鍵 <code>platform_id</code>；原始來源不會被修改。</div>}

            {/* SQLite 設定 */}
            {sourceType === 'sqlite' && (
            <>
            <Input
                label="SQLite 檔案路徑"
                help="本機或伺服器可讀取的 .db 檔路徑。若只是測試，可不儲存來源直接繼續。"
                value={sourcePath}
                onChange={(value) => {
                setSourcePath(value);
                setSourceId(null);
                setSchemaError(null);
                }}
            />
            <button
                onClick={saveSourceProfile}
                disabled={sourceSaving || !sourcePath.trim()}
                style={{ marginTop: -4, marginBottom: 16, border: '1px solid #185fa5', borderRadius: 8, padding: '8px 12px', color: '#185fa5', background: '#fff', cursor: 'pointer' }}
            >
                {sourceSaving ? '儲存中...' : '儲存為資料來源'}
            </button>
            </>
            )}

            {sourceType === 'postgresql' && <>
            <Input label="PostgreSQL Host" value={postgresConfig.host} onChange={(value) => setPostgresConfig({ ...postgresConfig, host: value })} />
            <Input label="Port" value={postgresConfig.port} onChange={(value) => setPostgresConfig({ ...postgresConfig, port: value })} />
            <Input label="Database" value={postgresConfig.database} onChange={(value) => setPostgresConfig({ ...postgresConfig, database: value })} />
            <Input label="Username" value={postgresConfig.username} onChange={(value) => setPostgresConfig({ ...postgresConfig, username: value })} />
            <Input label="Credential reference（後端環境變數名稱）" help="填變數名稱，不是資料庫密碼，例如 SOGAVKG_POSTGRES_PASSWORD。若在下方輸入密碼或已保存密碼，這欄請留白。" value={postgresConfig.credential_ref} onChange={(value) => setPostgresConfig({ ...postgresConfig, credential_ref: value })} />
            <Input label="PostgreSQL 密碼" type="password" value={postgresConfig.password} onChange={(value) => setPostgresConfig({ ...postgresConfig, password: value })} />
            <p style={{ marginTop: -6, color: '#667085', fontSize: 12 }}>密碼會由平台加密後儲存於資料庫，API 不會回傳密碼。若已選取既有來源且不更換密碼，可留白。</p>
            <button onClick={saveSourceProfile} disabled={sourceSaving || !postgresConfig.host || !postgresConfig.database || !postgresConfig.username || (!postgresConfig.credential_ref && !postgresConfig.password && !sourceId)} style={{ marginTop: -4, marginBottom: 16, border: '1px solid #185fa5', borderRadius: 8, padding: '8px 12px', color: '#185fa5', background: '#fff', cursor: 'pointer' }}>{sourceSaving ? '儲存中...' : sourceId ? '更新資料來源' : '儲存為資料來源'}</button>
            </>}

            {sourceType === 'google_sheets' && <>
            <Input label="Google 試算表／Drive Excel 檔案 ID" value={googleSheetsConfig.spreadsheet_id} onChange={(value) => setGoogleSheetsConfig({ ...googleSheetsConfig, spreadsheet_id: value })} />
            {!sourceId && sources.some((item) => item.source_type === 'google_sheets' && item.credential_configured) && <label style={{ display: 'block', marginBottom: 12 }}>共用已保存的 Google 憑證（選填）<select value={googleSheetsConfig.credential_source_id || ''} onChange={(event) => setGoogleSheetsConfig((current) => ({ ...current, credential_source_id: event.target.value, credential_ref: '', service_account_json: '' }))}><option value="">不共用已保存憑證</option>{sources.filter((item) => item.source_type === 'google_sheets' && item.credential_configured).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
            {googleSheetsConfig.credential_source_id ? <p style={{ marginTop: -4, color: '#475467', fontSize: 13 }}>此試算表會使用所選資料來源已加密保存的憑證。</p> : <>
            <Input label="Credential reference（後端環境變數名稱，可留白）" help="填後端已設定的變數名稱，不是 JSON 憑證內容。沒有使用環境變數時，請上傳 Service Account JSON 或選擇已保存憑證。" value={googleSheetsConfig.credential_ref} onChange={(value) => setGoogleSheetsConfig((current) => ({ ...current, credential_ref: value, service_account_json: '' }))} />
            {!googleSheetsConfig.credential_ref.trim() && <label style={{ display: 'block', marginBottom: 12 }}>上傳 Google Service Account JSON（與 Credential reference 擇一）<input type="file" accept=".json,application/json" onChange={async (event) => {
              const file = event.target.files?.[0];
              if (!file) return;
              try {
                const text = await file.text();
                const parsed = JSON.parse(text);
                if (parsed.type !== 'service_account' || !parsed.client_email || !parsed.private_key) throw new Error('請選擇有效的 Service Account JSON 憑證檔。');
                setGoogleSheetsConfig((current) => ({ ...current, credential_ref: '', credential_source_id: '', service_account_json: text }));
                setSchemaError(null);
              } catch (error) { setSchemaError(error.message || '無法讀取憑證檔。'); }
            }} /></label>}
            </>}
            {googleSheetsConfig.service_account_json && <p className="credential-upload-status" role="status">Service Account JSON 已讀取；按「儲存為資料來源」或「連線並讀取結構」後，系統會加密保存並用它連線。</p>}
            {!googleSheetsConfig.service_account_json && sourceId && sources.find((item) => item.id === sourceId)?.credential_configured && <p className="credential-upload-status" role="status">此來源已設定憑證；系統會使用已保存的憑證或有效的後端環境變數。</p>}
            <p style={{ marginTop: -6, color: '#667085', fontSize: 12 }}>憑證會加密儲存於平台資料庫。支援原生 Google 試算表與 Drive Excel；請將檔案分享給 Service Account 的 email。</p>
            <button onClick={saveSourceProfile} disabled={sourceSaving || !googleSheetsConfig.spreadsheet_id || (!googleSheetsConfig.credential_ref && !googleSheetsConfig.service_account_json && !googleSheetsConfig.credential_source_id && !sourceId)} style={{ marginTop: -4, marginBottom: 16, border: '1px solid #185fa5', borderRadius: 8, padding: '8px 12px', color: '#185fa5', background: '#fff', cursor: 'pointer' }}>{sourceSaving ? '儲存中...' : sourceId ? '更新資料來源' : '儲存為資料來源'}</button>
            </>}

            {sourceType === 'http_json' && <>
              <Input label="來源名稱" value={httpJsonConfig.name} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, name: value }))} />
              <Input label="HTTPS Base URL" help="僅支援公開 HTTPS API；本機與私有網路位址會被拒絕。" value={httpJsonConfig.base_url} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, base_url: value }))} />
              <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: '#555' }}>驗證方式<select value={httpJsonConfig.auth_type} onChange={(event) => setHttpJsonConfig((current) => ({ ...current, auth_type: event.target.value, api_token: '', api_username: '', api_password: '' }))} style={{ display: 'block', width: '100%', boxSizing: 'border-box', marginTop: 6, padding: '9px 11px', border: '1px solid #d8d8d8', borderRadius: 7 }}><option value="none">無驗證</option><option value="bearer">Bearer Token</option><option value="api_key">API Key 標頭</option><option value="basic">Basic 帳密</option></select></label>
              {httpJsonConfig.auth_type === 'bearer' && <Input label="Bearer Token" type="password" value={httpJsonConfig.api_token} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_token: value }))} />}
              {httpJsonConfig.auth_type === 'api_key' && <><Input label="API Key 標頭名稱" value={httpJsonConfig.api_key_header} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_key_header: value }))} /><Input label="API Key" type="password" value={httpJsonConfig.api_token} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_token: value }))} /></>}
              {httpJsonConfig.auth_type === 'basic' && <><Input label="API 帳號" value={httpJsonConfig.api_username} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_username: value }))} /><Input label="API 密碼" type="password" value={httpJsonConfig.api_password} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_password: value }))} /></>}
              <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: '#555' }}>匯入 OpenAPI 3.0／3.1 規格（選填）<input type="file" accept=".json,.yaml,.yml,application/json,text/yaml" onChange={(event) => importHttpOpenApi(event.target.files?.[0])} style={{ display: 'block', marginTop: 6 }} /></label>
              {httpOpenApiOperations.some((item) => item.can_list !== false) && <div style={{ display: 'flex', gap: 8, alignItems: 'end', marginBottom: 14, flexWrap: 'wrap' }}><label style={{ flex: '1 1 280px', fontSize: 13, color: '#555' }}>選擇 GET 端點<select value={httpOpenApiPath} onChange={(event) => setHttpOpenApiPath(event.target.value)} style={{ display: 'block', width: '100%', boxSizing: 'border-box', marginTop: 6, padding: '9px 11px', border: '1px solid #d8d8d8', borderRadius: 7 }}><option value="">選擇規格中的端點</option>{httpOpenApiOperations.filter((operation) => operation.can_list !== false).map((operation) => <option key={`${operation.path}:${operation.operation_id}`} value={operation.path}>{operation.summary} · {operation.path}</option>)}</select></label><button type="button" disabled={!httpOpenApiPath} onClick={addHttpOpenApiResource}>加入 GET 端點</button></div>}
              <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: '#555' }}>API 資源設定（JSON；每個資源會成為一張資料表）<textarea rows="12" value={httpJsonConfig.resources_json} onChange={(event) => setHttpJsonConfig((current) => ({ ...current, resources_json: event.target.value }))} placeholder={'[{"name":"assets","path":"/v1/assets","records_path":"data.items","pagination":{"type":"offset","page_size":100,"max_pages":20},"filter_params":{"asset_code":"code"}}]'} style={{ display: 'block', width: '100%', boxSizing: 'border-box', marginTop: 6, padding: '10px 12px', border: '1px solid #d8d8d8', borderRadius: 7, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: 12 }} /></label>
              <p style={{ marginTop: -4, color: '#667085', fontSize: 12 }}>只呼叫唯讀 GET。Token、API Key 與密碼會加密保存，不會寫進 Mapping 或瀏覽器草稿。可在資源 JSON 設定 records_path、分頁、固定參數及欄位查詢參數。</p>
              <button onClick={saveSourceProfile} disabled={sourceSaving || !httpJsonConfig.base_url.trim() || !httpJsonConfig.resources_json.trim()} style={{ marginTop: -4, marginBottom: 16, border: '1px solid #185fa5', borderRadius: 8, padding: '8px 12px', color: '#185fa5', background: '#fff', cursor: 'pointer' }}>{sourceSaving ? '儲存中...' : sourceId ? '更新資料來源' : '儲存為資料來源'}</button>
            </>}

            {/* 尚未支援的資料來源 */}
            {sourceType !== 'sqlite' && sourceType !== 'postgresql' && sourceType !== 'google_sheets' && sourceType !== 'http_json' && sourceType !== 'uploaded_file' && sourceType !== 'prepared_dataset' && (
            <div
                style={{
                padding: 12,
                background: '#f7f7f7',
                borderRadius: 8,
                color: '#777',
                fontSize: 13,
                marginBottom: 16,
                }}
            >
                此資料來源目前尚未接入 Adapter。
            </div>
            )}

            {/* Schema Discovery Error */}
            {schemaError && (
            <div className="source-schema-error" role="alert" aria-live="assertive">
                <strong>資料來源連線失敗</strong>
                <p>{schemaError}</p>
            </div>
            )}

            {/* 連線 + Schema Discovery */}
            <button
            onClick={async () => {
                await loadSchema();
            }}
            disabled={
                schemaLoading ||
                !(sourceType === 'sqlite' || sourceType === 'postgresql' || sourceType === 'google_sheets' || sourceType === 'http_json' || sourceType === 'uploaded_file' || sourceType === 'prepared_dataset')
            }
            style={{
                background:
                sourceType === 'sqlite' || sourceType === 'postgresql' || sourceType === 'google_sheets' || sourceType === 'http_json' || sourceType === 'uploaded_file' || sourceType === 'prepared_dataset'
                    ? '#185fa5'
                    : '#aaa',

                color: '#fff',
                border: 'none',
                borderRadius: 8,
                padding: '10px 16px',

                cursor:
                sourceType === 'sqlite' || sourceType === 'postgresql' || sourceType === 'google_sheets' || sourceType === 'http_json' || sourceType === 'uploaded_file' || sourceType === 'prepared_dataset'
                    ? 'pointer'
                    : 'not-allowed',

                fontWeight: 600,
            }}
            >
            {schemaLoading
                ? '讀取中...'
                : '連線並讀取 Schema'}
            </button>

            {buildSources.length > 0 && <section aria-label="本次建置的資料來源"><h4>本次建置的資料來源</h4><ul>{buildSources.map((item) => <li key={item.id}>{item.name} · {item.status === 'error' ? `連線失敗：${item.error}` : `已連線（${item.schema?.tables?.length || 0} 張表）`} <button type="button" onClick={() => { const source = sources.find((entry) => entry.id === item.id); if (!source) return; setSourceId(source.id); setSourceType(source.source_type); setSourcePath(source.config.path || ''); setSchema(item.schema); setSchemaError(item.error || null); if (source.source_type === 'postgresql') setPostgresConfig({ host: source.config.host || '', port: String(source.config.port || 5432), database: source.config.database || '', username: source.config.username || '', credential_ref: source.config.credential_ref || '', password: '' }); if (source.source_type === 'google_sheets') setGoogleSheetsConfig({ spreadsheet_id: source.config.spreadsheet_id || '', credential_ref: source.config.credential_ref || '', service_account_json: '' }); if (source.source_type === 'http_json') setHttpJsonConfig({ name: source.name, base_url: source.config.base_url || '', auth_type: source.config.auth_type || 'none', api_key_header: source.config.api_key_header || 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify(source.config.resources || [], null, 2) }); }}>編輯／重新驗證</button> <button type="button" onClick={() => { setBuildSources((current) => current.filter((source) => source.id !== item.id)); if (sourceId === item.id) { setSourceId(null); setSchema(null); setSchemaError(null); setSourcePath(''); setPostgresConfig({ host: '', port: '5432', database: '', username: '', credential_ref: '', password: '' }); setGoogleSheetsConfig({ spreadsheet_id: '', credential_ref: '', credential_source_id: '', service_account_json: '' }); setHttpJsonConfig({ name: '', base_url: '', auth_type: 'none', api_key_header: 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify([{ name: 'records', path: '/v1/records', records_path: 'data', pagination: { type: 'auto', page_size: 50, max_pages: 100 }, params: {}, filter_params: {}, api_parameters: [] }], null, 2) }); } setEntities((current) => current.filter((entity) => entity.sourceId !== item.id)); setSelectedTables((current) => current.filter((key) => !key.startsWith(`${item.id}::`))); }}>移除</button></li>)}</ul></section>}
            <button type="button" onClick={() => { setSourceId(null); setSchema(null); setSchemaError(null); setSourcePath(''); setPostgresConfig({ host: '', port: '5432', database: '', username: '', credential_ref: '', password: '' }); setGoogleSheetsConfig({ spreadsheet_id: '', credential_ref: googleSheetsConfig.credential_ref, credential_source_id: sourceType === 'google_sheets' ? sourceId : '', service_account_json: '' }); setHttpJsonConfig({ name: '', base_url: '', auth_type: 'none', api_key_header: 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify([{ name: 'records', path: '/v1/records', records_path: 'data', pagination: { type: 'auto', page_size: 50, max_pages: 100 }, params: {}, filter_params: {}, api_parameters: [] }], null, 2) }); }}>{sourceType === 'google_sheets' ? '＋ 新增試算表' : '＋ 新增資料來源'}</button>
            {/* 成功 */}
            {schema && (
            <div
                style={{
                marginTop: 14,
                padding: 12,
                background: '#eaf7ef',
                borderRadius: 8,
                fontSize: 13,
                }}
            >
                ✓ 連線成功，共發現{' '}
                <strong>
                {schema.tables?.length || 0}
                </strong>{' '}
                個資料表
            </div>
            )}
        </Card>
        </>
    );
    }

    if (step === 1) {
    return (
        <Card title="選擇資料表">
        {!schema && !buildSources.length && (
            <div
            style={{
                padding: 14,
                borderRadius: 8,
                background: '#f7f7f7',
                color: '#777',
            }}
            >
            尚未載入 Schema，請先回到「資料來源」步驟連線。
            </div>
        )}

        {mappingTemplates.length > 0 && <label style={{ display: 'block', marginBottom: 16, padding: 12, borderRadius: 8, background: '#f5f8fc', fontSize: 13 }}>
          套用語意範本（選用）
          <select value={selectedTemplateId} onChange={(event) => {
            const id = event.target.value;
            setSelectedTemplateId(id);
            const template = mappingTemplates.find((item) => item.id === id);
            if (template) setEntities((current) => applyMappingTemplate(current, template, existingMappings));
          }} style={{ display: 'block', width: '100%', marginTop: 6, padding: 9, border: '1px solid #d0d5dd', borderRadius: 7, background: '#fff' }}>
            <option value="">選擇範本…</option>
            {mappingTemplates.map((template) => <option key={template.id} value={template.id}>{template.name}</option>)}
          </select>
          <span style={{ display: 'block', marginTop: 6, color: '#667085' }}>{mappingTemplates.find((item) => item.id === selectedTemplateId)?.description || '範本只提供語意名稱與欄位對應建議；實際資料表與欄位仍由你確認，可在後續步驟修改。'}</span>
        </label>}

        {(buildSources.length ? buildSources.flatMap((source) => (source.schema?.tables || []).map((table, index) => ({ ...table, _sourceId: source.id, _sourceName: source.name, _first: index === 0 }))) : (schema?.tables || []).map((table) => ({ ...table, _sourceId: sourceId }))).map((table) => {
          const tableSourceId = table._sourceId;
          const currentMappedEntity = entities.find((item) => item.sourceTable === table.name && item.sourceId === tableSourceId);
          const usedTemplateEntities = new Set(entities.filter((item) => mappingKey(item) !== mappingKey({ sourceId: tableSourceId, sourceTable: table.name })).map((item) => item.entity));
          return (
            <div
            key={`${tableSourceId}:${table.name}`}
            style={{
                border: '1px solid #eee',
                borderRadius: 10,
                padding: 16,
                marginBottom: 16,
                background: '#fff',
            }}
            >
            {table._first && <h4>{table._sourceName}</h4>}
            <div
                style={{
                display: 'flex',
                justifyContent: 'space-between',
                alignItems: 'center',
                marginBottom: 12,
                }}
            >
                <div>
                <div
                    style={{
                    fontWeight: 700,
                    fontSize: 15,
                    }}
                >
                    {table._sourceName && `${table._sourceName} / `}{table.name}
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: '#888',
                    marginTop: 3,
                    }}
                >
                    {Number.isFinite(table.row_count) ? `${table.row_count} 筆` : '筆數未知'}
                </div>
                {selectedTemplateId && <select aria-label={`${table.name} 的範本概念`} value={currentMappedEntity?.entity || ''} onChange={(event) => {
                  const selectedEntity = currentMappedEntity;
                  const activeTemplate = mappingTemplates.find((item) => item.id === selectedTemplateId);
                  const definition = activeTemplate?.entities.find((item) => item.entity === event.target.value);
                  if (!selectedEntity || !definition) return;
                  setEntities((current) => {
                    const updated = current.map((item) => item.sourceTable === table.name && item.sourceId === tableSourceId ? applyEntityTemplate(item, definition) : item);
                    return updated.map((item) => {
                      const itemDefinition = activeTemplate.entities.find((candidate) => candidate.entity === item.entity);
                      return itemDefinition ? applyEntityTemplate(item, itemDefinition, activeTemplate.relations, [...updated, ...existingMappings]) : item;
                    });
                  });
                }} style={{ marginTop: 8, padding: 6, maxWidth: '100%', border: '1px solid #d0d5dd', borderRadius: 6, background: '#fff', fontSize: 12 }}>
                  <option value="">選擇語意類型…</option>
                  {mappingTemplates.find((item) => item.id === selectedTemplateId)?.entities.filter((item) => !usedTemplateEntities.has(item.entity) || item.entity === currentMappedEntity?.entity).map((item) => <option key={item.entity} value={item.entity}>{item.entity} · {item.label}</option>)}
                </select>}
                </div>

                <label
                style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 6,
                    fontSize: 13,
                }}
                >
                <input
                    type="checkbox"
                    checked={selectedTables.includes(mappingKey({ sourceId: tableSourceId, sourceTable: table.name }))}
                    onChange={(e) => {
                    if (e.target.checked) {
                        setSelectedTables((prev) => [
                        ...prev,
                        mappingKey({ sourceId: tableSourceId, sourceTable: table.name }),
                        ]);
                    } else {
                        setSelectedTables((prev) =>
                        prev.filter((name) => name !== mappingKey({ sourceId: tableSourceId, sourceTable: table.name }))
                        );
                    }
                    }}
                />

                納入這份資料模型
                <HelpTip>讀取結構後會預設選取全部資料表。取消勾選代表忽略此表；不會複製或修改原始資料。</HelpTip>
                </label>
            </div>

            <table
                style={{
                width: '100%',
                borderCollapse: 'collapse',
                fontSize: 13,
                }}
            >
                <thead>
                <tr
                    style={{
                    background: '#f7f7f7',
                    textAlign: 'left',
                    }}
                >
                    <th style={{ padding: 8 }}>
                    Column
                    </th>

                    <th style={{ padding: 8 }}>
                    Type
                    </th>

                    <th style={{ padding: 8 }}>
                    PK
                    </th>

                    <th style={{ padding: 8 }}>
                    Nullable
                    </th>
                </tr>
                </thead>

                <tbody>
                {table.columns.map((column) => (
                    <tr
                    key={column.name}
                    style={{
                        borderTop: '1px solid #eee',
                    }}
                    >
                    <td style={{ padding: 8 }}>
                        {column.name}
                    </td>

                    <td style={{ padding: 8 }}>
                        {column.type || '-'}
                    </td>

                    <td style={{ padding: 8 }}>
                        {column.primary_key ? '✓' : ''}
                    </td>

                    <td style={{ padding: 8 }}>
                        {column.nullable ? 'Yes' : 'No'}
                    </td>
                    </tr>
                ))}
                </tbody>
            </table>

            {table.foreign_keys?.length > 0 && (
                <div
                style={{
                    marginTop: 14,
                    paddingTop: 12,
                    borderTop: '1px solid #eee',
                }}
                >
                <div
                    style={{
                    fontWeight: 600,
                    fontSize: 13,
                    marginBottom: 8,
                    }}
                >
                    系統偵測到的資料關聯
                    <HelpTip>這些是資料庫已宣告的欄位對應，下一步會用它們預填關係。Google Sheets 可稍後手動建立關係。</HelpTip>
                </div>

                {table.foreign_keys.map((fk, index) => (
                    <div
                    key={`${fk.column}-${index}`}
                    style={{
                        fontSize: 13,
                        color: '#666',
                        marginBottom: 5,
                    }}
                    >
                    {fk.column}
                    {' → '}
                    {fk.target_table}.{fk.target_column}
                    </div>
                ))}
                </div>
            )}

            {table.sample_rows?.length > 0 && (
                <div
                style={{
                    marginTop: 14,
                    paddingTop: 12,
                    borderTop: '1px solid #eee',
                }}
                >
                <div
                    style={{
                    fontWeight: 600,
                    fontSize: 13,
                    marginBottom: 8,
                    }}
                >
                    範例資料
                    <HelpTip>僅供你確認欄位內容與格式，最多顯示少量資料列。</HelpTip>
                </div>

                <div
                    style={{
                    overflowX: 'auto',
                    }}
                >
                    <table
                    style={{
                        width: '100%',
                        borderCollapse: 'collapse',
                        fontSize: 12,
                    }}
                    >
                    <thead>
                        <tr
                        style={{
                            background: '#fafafa',
                            textAlign: 'left',
                        }}
                        >
                        {Object.keys(
                            table.sample_rows[0]
                        ).map((key) => (
                            <th
                            key={key}
                            style={{
                                padding: 7,
                                borderBottom:
                                '1px solid #eee',
                            }}
                            >
                            {key}
                            </th>
                        ))}
                        </tr>
                    </thead>

                    <tbody>
                        {table.sample_rows.map(
                        (row, rowIndex) => (
                            <tr key={rowIndex}>
                            {Object.keys(
                                table.sample_rows[0]
                            ).map((key) => (
                                <td
                                key={key}
                                style={{
                                    padding: 7,
                                    borderBottom:
                                    '1px solid #eee',
                                    whiteSpace: 'nowrap',
                                }}
                                >
                                {String(
                                    row[key] ?? ''
                                )}
                                </td>
                            ))}
                            </tr>
                        )
                        )}
                    </tbody>
                    </table>
                </div>
                </div>
            )}
            </div>
          );
        })}
        </Card>
    );
    }

    if (step === 2) {
    const selectedEntities = entities.filter(
        (entity) =>
        selectedTables.includes(mappingKey(entity))
    );
    if (selectedEntities.length === 0) {
        return (
        <Card title="資料類型與欄位">
            <div
            style={{
                padding: 14,
                background: '#f7f7f7',
                borderRadius: 8,
                color: '#777',
            }}
            >
            尚未選擇任何資料表，請回到 Schema 步驟至少選擇一個 table。
            </div>
        </Card>
        );
    }

    return (
        <Card title="資料類型與欄位">
        <div style={{ margin: '-4px 0 18px', padding: '10px 12px', borderRadius: 7, background: '#f7f7f7', color: '#475467', fontSize: 13 }}>
          各資料表的欄位設定會分別保留。
        </div>
        {selectedEntities.map((entity) => {
            const entityIndex = entities.findIndex(
            (item) =>
                mappingKey(item) === mappingKey(entity)
            );

            return (
            <div
                key={mappingKey(entity)}
                style={{
                border: '1px solid #eee',
                borderRadius: 10,
                padding: 16,
                marginBottom: 18,
                }}
            >
                <div
                style={{
                    fontWeight: 700,
                    fontSize: 15,
                    marginBottom: 14,
                }}
                >
                {buildSources.find((source) => source.id === entity.sourceId)?.name || sources.find((source) => source.id === entity.sourceId)?.name || entity.sourceType} / {entity.sourceTable}
                </div>

                <div
                style={{
                    display: 'grid',
                    gridTemplateColumns:
                    'repeat(2, minmax(0, 1fr))',
                    gap: 12,
                    marginBottom: 18,
                }}
                >
                <Input
                    label="資料類型代號"
                    help="供系統與 API 使用的識別名稱，請依資料用途命名，建議不要有空格。"
                    value={entity.entity}
                    onChange={(value) => {
                    const next = structuredClone(
                        entities
                    );

                    next[entityIndex].entity =
                        value;

                    setEntities(next);
                    }}
                />

                <Input
                    label="顯示名稱"
                    help="介面上顯示給使用者看的名稱，可使用你領域中的常用名稱。"
                    value={entity.label}
                    onChange={(value) => {
                    const next = structuredClone(
                        entities
                    );

                    next[entityIndex].label =
                        value;

                    setEntities(next);
                    }}
                />

                <Input
                    label="圖譜節點標籤"
                    help="進階設定：圖譜中的技術標籤。一般可沿用資料類型代號。"
                    value={entity.nodeLabel}
                    onChange={(value) => {
                    const next = structuredClone(
                        entities
                    );

                    next[entityIndex].nodeLabel =
                        value;

                    setEntities(next);
                    }}
                />

                <div className="mapping-description-field">
                  <label htmlFor={`entity-description-${entityIndex}`}>資料類型語意描述</label>
                  <textarea
                    id={`entity-description-${entityIndex}`}
                    rows={3}
                    maxLength={1200}
                    value={entity.description || ''}
                    onChange={(event) => {
                      const next = structuredClone(entities);
                      next[entityIndex].description = event.target.value;
                      setEntities(next);
                    }}
                    placeholder="說明這類資料代表什麼、記錄哪些內容，以及與其他資料類型的差異。"
                  />
                  <div className="row-between">
                    <small>供 AI 查詢前尋找相關資料類型；只描述 Schema，不包含資料列。</small>
                    <button type="button" disabled={!!generatingDescriptionEntity} onClick={async () => {
                      setGeneratingDescriptionEntity(entity.entity);
                      setBuildError(null);
                      try {
                        const response = await authenticatedFetch(apiUrl(`/builder/projects/${encodeURIComponent(projectId)}/schema-description`), {
                          method: 'POST', headers: { 'Content-Type': 'application/json' },
                          body: JSON.stringify({
                            entity: entity.entity, label: entity.label, description: entity.description || '',
                            properties: Object.fromEntries(entity.properties.map((property) => [property.property, { column: property.column, label: property.label || property.property, type: property.type }])),
                            relations: Object.fromEntries((entity.relations || []).map((relation) => [relation.name, { label: relation.label, target: { entity: relation.targetEntity }, ingestion: { foreign_key: relation.foreignKey, target_key: relation.targetKey } }])),
                          }),
                        });
                        const body = await response.json().catch(() => ({}));
                        if (!response.ok) throw new Error(body.detail || `HTTP ${response.status}`);
                        const next = structuredClone(entities);
                        next[entityIndex].description = body.description || '';
                        setEntities(next);
                      } catch (error) { setBuildError(`無法產生語意描述：${error.message}`); }
                      finally { setGeneratingDescriptionEntity(''); }
                    }}>{generatingDescriptionEntity === entity.entity ? 'AI 撰寫中…' : '由 AI 生成'}</button>
                  </div>
                </div>

                <label>實例節點顯示欄位<select value={entity.displayProperty || ''} onChange={(event) => { const next = structuredClone(entities); next[entityIndex].displayProperty = event.target.value; setEntities(next); }}><option value="">自動選擇（name／title／label）</option>{entity.properties.map((property) => <option key={property.property} value={property.property}>{property.property} · {property.column}</option>)}</select><small>圖譜實例顯示此欄位的值；空白時會退回主鍵。</small></label>

                <Input
                    label="唯一編號欄位"
                    help="用來辨識每一筆資料。不可為空，且應避免重複；例如 id、asset_code。"
                    value={entity.primaryKey}
                    onChange={(value) => {
                    const next = structuredClone(
                        entities
                    );

                    next[entityIndex].primaryKey =
                        value;

                    setEntities(next);
                    }}
                />
                </div>

                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 8, flexWrap: 'wrap' }}>
                  <div style={{ fontWeight: 600, fontSize: 13 }}>要顯示的欄位 <HelpTip>左側是原始欄位；中間是它在知識圖譜中的名稱。名稱可調整，但原始欄位不會被修改。</HelpTip></div>
                  <button type="button" disabled={vocabularyRecommendationBusy} onClick={recommendVocabularyFields}>{vocabularyRecommendationBusy ? 'AI 分析中…' : 'AI 建議詞彙欄位'}</button>
                </div>
                {vocabularyRecommendationMessage && <small role="status" style={{ display: 'block', marginBottom: 8 }}>{vocabularyRecommendationMessage}</small>}

                <div
                style={{
                    display: 'grid',
                    gridTemplateColumns:
                    'minmax(120px, 1fr) 36px minmax(120px, 1fr) 110px minmax(130px, 1fr)',
                    gap: 8,
                    alignItems: 'center',
                }}
                >
                <div
                    style={{
                    fontSize: 12,
                    color: '#777',
                    }}
                >
                    Source Column
                </div>

                <div />

                <div
                    style={{
                    fontSize: 12,
                    color: '#777',
                    }}
                >
                    圖譜欄位名稱
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: '#777',
                    }}
                >
                    資料格式
                </div>

                <div style={{ fontSize: 12, color: '#777' }}>納入詞彙表 <HelpTip>勾選後，系統會保留此欄的原始詞值及來源，供 AI 查詢時找候選值；相似寫法不會自動合併。</HelpTip></div>

                {entity.properties.map(
                    (property, propertyIndex) => (
                    <div
                        key={`${entity.sourceTable}-${property.column}`}
                        style={{
                        display: 'contents',
                        }}
                    >
                        <div
                        style={{
                            padding: 9,
                            border: '1px solid #ddd',
                            borderRadius: 7,
                            background: '#fafafa',
                        }}
                        >
                        {property.column}

                        {property.primaryKey && (
                            <span
                            style={{
                                marginLeft: 6,
                                fontSize: 11,
                                color: '#185fa5',
                            }}
                            >
                            PK
                            </span>
                        )}
                        </div>

                        <div
                        style={{
                            textAlign: 'center',
                            color: '#999',
                        }}
                        >
                        →
                        </div>

                        <input
                        value={property.property}
                        onChange={(e) => {
                            const next =
                            structuredClone(
                                entities
                            );

                            next[
                            entityIndex
                            ].properties[
                            propertyIndex
                            ].property =
                            e.target.value;

                            setEntities(next);
                        }}
                        style={{
                            padding: 9,
                            border:
                            '1px solid #ddd',
                            borderRadius: 7,
                        }}
                        />

                        <select
                        value={property.type}
                        onChange={(e) => {
                            const next =
                            structuredClone(
                                entities
                            );

                            next[
                            entityIndex
                            ].properties[
                            propertyIndex
                            ].type =
                            e.target.value;

                            setEntities(next);
                        }}
                        style={{
                            padding: 9,
                            border:
                            '1px solid #ddd',
                            borderRadius: 7,
                            background: '#fff',
                        }}
                        >
                        <option value="string">
                            string
                        </option>

                        <option value="number">
                            number
                        </option>

                        <option value="boolean">
                            boolean
                        </option>
                        </select>

                        <label style={{ display: 'flex', alignItems: 'center', gap: 6, fontSize: 12 }} title={property.vocabularyReason || '詞彙表會保存原始詞值與來源欄位。'}>
                          <input type="checkbox" checked={!!property.vocabularyIndex} onChange={(event) => {
                            const next = structuredClone(entities);
                            next[entityIndex].properties[propertyIndex].vocabularyIndex = event.target.checked;
                            setEntities(next);
                          }} />
                          {property.vocabularyReason ? '已依 AI 建議' : '收錄詞彙'}
                        </label>
                    </div>
                    )
                )}
                </div>
            </div>
            );
        })}
        </Card>
    );
    }

    if (step === 3) {
    const selectedEntities = entities.filter(
        (entity) =>
        selectedTables.includes(mappingKey(entity))
    );

    if (selectedEntities.length === 0) {
        return (
        <Card title="資料之間的關係">
            <div
            style={{
                padding: 14,
                background: '#f7f7f7',
                borderRadius: 8,
                color: '#777',
            }}
            >
            尚未選擇任何資料表，請先回到 Schema 步驟。
            </div>
        </Card>
        );
    }

    const entitiesWithRelations = selectedEntities;
    const relationTargets = [
      ...selectedEntities,
      ...existingMappings.filter((mapping) => !selectedEntities.some((entity) => entity.entity === mapping.entity)),
    ];

    return (
        <Card title="資料之間的關係">

        {selectedEntities.some((entity) => entity.relationIntents?.length) && <div className="notice" style={{ marginBottom: 16 }}><strong>資料導入確認的關係</strong><p>已確認的候選已保存。若目標資料類型尚未 Mapping，請先建立目標 Mapping，再回到資料導入重新檢查並確認此表的關係，保存後重新載入；系統會將可精確對應的關係帶入草稿。帶入後仍須檢查並驗證。</p>{selectedEntities.flatMap((entity) => (entity.relationIntents || []).map((intent) => <div key={`${entity.sourceTable}:${intent.candidate_id}`}>{entity.entity}.{intent.foreign_key} → {intent.target_table}.{intent.target_key}（目標 Mapping 尚未找到）</div>))}</div>}

        {entitiesWithRelations.map((entity) => {
            const entityIndex = entities.findIndex(
            (item) =>
                mappingKey(item) === mappingKey(entity)
            );

            return (
            <div
                key={mappingKey(entity)}
                style={{
                border: '1px solid #eee',
                borderRadius: 10,
                padding: 16,
                marginBottom: 18,
                }}
            >
                <div
                style={{
                    fontWeight: 700,
                    fontSize: 16,
                    marginBottom: 16,
                }}
                >
                {entity.entity}
                <span
                    style={{
                    fontWeight: 400,
                    color: '#888',
                    fontSize: 12,
                    marginLeft: 8,
                    }}
                >
                    ({entity.sourceTable})
                </span>
                <button
                  onClick={() => {
                    const next = structuredClone(entities);
                    next[entityIndex].relations = [...(next[entityIndex].relations || []), {
                      name: 'related_to', label: '關聯到', relationshipType: 'RELATED_TO',
                      foreignKey: '', targetEntity: relationTargets.find((item) => item.entity !== entity.entity)?.entity || entity.entity,
                      targetKey: 'id', displayProperty: 'name',
                    }];
                    setEntities(next);
                  }}
                  style={{ float: 'right', border: '1px solid #185fa5', borderRadius: 7, padding: '6px 9px', color: '#185fa5', background: '#fff', cursor: 'pointer', fontSize: 12 }}
                >
                  ＋ 新增關係
                </button>
                </div>

                {entity.relations?.length === 0 && <div style={{ padding: 12, borderRadius: 7, background: '#f7f7f7', color: '#667085', fontSize: 13 }}>尚未設定關係。若這個資料類型需要連到其他資料，請按右上角「新增關係」。</div>}

                {entity.relations?.map(
                (relation, relationIndex) => (
                    <div
                    key={`${entity.sourceTable}-${relationIndex}`}
                    style={{
                        border: '1px solid #eee',
                        borderRadius: 8,
                        padding: 14,
                        marginBottom: 14,
                        background: '#fafafa',
                    }}
                    >
                    <div style={{ position: 'relative', marginBottom: 12, padding: '10px 36px 10px 12px', borderRadius: 7, background: '#eef6ff', color: '#344054', fontSize: 13 }}>
                      <strong>目前的對應：</strong> {entity.entity}.<code>{relation.foreignKey || '來源欄位'}</code> → {relation.targetEntity || '目標資料類型'}.<code>{relation.targetKey || '唯一編號欄位'}</code>
                      <button
                        onClick={() => {
                          const next = structuredClone(entities);
                          next[entityIndex].relations.splice(relationIndex, 1);
                          setEntities(next);
                        }}
                        aria-label="刪除這個關係"
                        title="刪除這個關係"
                        style={{ position: 'absolute', top: 7, right: 7, width: 24, height: 24, border: 0, borderRadius: '50%', color: '#b42318', background: 'transparent', cursor: 'pointer', fontSize: 19, lineHeight: '22px' }}
                      >
                        ×
                      </button>
                    </div>
                    <div
                        style={{
                        display: 'grid',
                        gridTemplateColumns: '1fr 1fr',
                        gap: 12,
                        }}
                    >
                        <Input
                        label="關係代號"
                        help="進階設定：供系統識別關係的英文名稱，例如 belongs_to。通常可沿用預設值。"
                        containerStyle={{ order: 5 }}
                        value={relation.name}
                        onChange={(value) => {
                            const next =
                            structuredClone(entities);

                            next[
                            entityIndex
                            ].relations[
                            relationIndex
                            ].name = value;

                            setEntities(next);
                        }}
                        />

                        <Input
                        label="關係顯示名稱"
                        help="在圖譜上顯示的關係名稱，例如「屬於」。通常可沿用預設值。"
                        containerStyle={{ order: 6 }}
                        value={relation.label}
                        onChange={(value) => {
                            const next =
                            structuredClone(entities);

                            next[
                            entityIndex
                            ].relations[
                            relationIndex
                            ].label = value;

                            setEntities(next);
                        }}
                        />

                        <Input
                        label="圖譜關係類型"
                        help="進階設定：圖譜內部使用的技術名稱，例如 BELONGS_TO。通常不需要修改。"
                        containerStyle={{ order: 7 }}
                        value={relation.relationshipType}
                        onChange={(value) => {
                            const next =
                            structuredClone(entities);

                            next[
                            entityIndex
                            ].relations[
                            relationIndex
                            ].relationshipType =
                            value;

                            setEntities(next);
                        }}
                        />

                        <Input
                        label="來源欄位"
                        help="目前資料表中，用來連接目標資料的欄位。"
                        containerStyle={{ order: 1 }}
                        value={relation.foreignKey}
                        onChange={(value) => {
                            const next =
                            structuredClone(entities);

                            next[
                            entityIndex
                            ].relations[
                            relationIndex
                            ].foreignKey =
                            value;

                            setEntities(next);
                        }}
                        />

                        <div style={{ order: 2 }}>
                        <div
                            style={{
                            fontSize: 13,
                            color: '#555',
                            marginBottom: 6,
                            }}
                        >
                            要連到的資料類型
                            <HelpTip>選擇來源連結欄位所指向的資料類型。</HelpTip>
                        </div>

                        <select
                            value={relation.targetEntity}
                            onChange={(e) => {
                            const next =
                                structuredClone(entities);

                            next[
                                entityIndex
                            ].relations[
                                relationIndex
                            ].targetEntity =
                                e.target.value;

                            setEntities(next);
                            }}
                            style={{
                            width: '100%',
                            boxSizing: 'border-box',
                            padding: '9px 11px',
                            border: '1px solid #d8d8d8',
                            borderRadius: 7,
                            background: '#fff',
                            }}
                        >
                            {relationTargets.map(
                            (targetEntity) => (
                                <option
                                key={
                                    targetEntity.sourceTable || targetEntity.entity
                                }
                                value={
                                    targetEntity.entity
                                }
                                >
                                {
                                    targetEntity.entity
                                }
                                </option>
                            )
                            )}
                        </select>
                        </div>

                        <Input
                        label="目標的唯一編號欄位"
                        help="目標資料類型中用來比對的欄位，通常是 id。來源欄位的值必須能在這個欄位找到。"
                        containerStyle={{ order: 3 }}
                        value={relation.targetKey}
                        onChange={(value) => {
                            const next =
                            structuredClone(entities);

                            next[
                            entityIndex
                            ].relations[
                            relationIndex
                            ].targetKey =
                            value;

                            setEntities(next);
                        }}
                        />

                        <Input
                        label="關係顯示欄位"
                        help="展開關係時，目標資料要顯示哪個欄位，例如名稱 name。"
                        containerStyle={{ order: 4 }}
                        value={
                            relation.displayProperty
                        }
                        onChange={(value) => {
                            const next =
                            structuredClone(entities);

                            next[
                            entityIndex
                            ].relations[
                            relationIndex
                            ].displayProperty =
                            value;

                            setEntities(next);
                        }}
                        />
                    </div>

                    <div
                        style={{
                        marginTop: 14,
                        padding: 12,
                        borderRadius: 8,
                        background: '#fff',
                        fontSize: 13,
                        }}
                    >
                        <strong>使用者看到的關係</strong>

                        <div
                        style={{
                            marginTop: 8,
                            color: '#666',
                        }}
                        >
                        每筆 {entity.entity} 的 <code>{relation.foreignKey}</code> 會連到 {relation.targetEntity} 的 <code>{relation.targetKey}</code>。
                        </div>

                        <div
                        style={{
                            marginTop: 4,
                            color: '#999',
                            fontSize: 12,
                        }}
                        >
                        圖譜會顯示為「{entity.entity} {relation.label || relation.name} {relation.targetEntity}」。
                        </div>
                    </div>
                    </div>
                )
                )}
            </div>
            );
        })}
        </Card>
    );
    }

    if (step === 4) {
    const selectedEntities = entities.filter(
        (entity) =>
        selectedTables.includes(mappingKey(entity))
    );

    if (selectedEntities.length === 0) {
        return (
        <Card title="Preview">
            <div
            style={{
                padding: 14,
                background: '#f7f7f7',
                borderRadius: 8,
                color: '#777',
            }}
            >
            尚未選擇任何資料表，請回到 Schema 步驟。
            </div>
        </Card>
        );
    }

    return (
        <>
        {/* ==========================================
            Graph Structure Preview
        ========================================== */}
        <Card title="資料模型預覽">
            <div
            style={{
                fontSize: 13,
                color: '#666',
                marginBottom: 18,
            }}
            >
            以下是目前設定預計投影到知識圖譜的資料類型與關係，不會複製或修改原始資料。
            </div>

            {/* Entities */}
            <div
            style={{
                display: 'flex',
                flexWrap: 'wrap',
                gap: 12,
                marginBottom: 24,
            }}
            >
            {selectedEntities.map((entity) => (
                <div
                key={mappingKey(entity)}
                style={{
                    minWidth: 160,
                    padding: 14,
                    border: '1px solid #185fa5',
                    borderRadius: 10,
                    background: '#e6f1fb',
                }}
                >
                <div
                    style={{
                    fontWeight: 700,
                    color: '#185fa5',
                    }}
                >
                    {entity.entity}
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: '#666',
                    marginTop: 4,
                    }}
                >
                    Table: {entity.sourceTable}
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: '#666',
                    marginTop: 3,
                    }}
                >
                    PK: {entity.primaryKey}
                </div>

                <div
                    style={{
                    marginTop: 10,
                    paddingTop: 8,
                    borderTop: '1px solid #cbdceb',
                    fontSize: 12,
                    color: '#555',
                    }}
                >
                    {entity.properties.length} properties
                </div>
                </div>
            ))}
            </div>

            {/* Relations */}
            <div
            style={{
                fontWeight: 600,
                fontSize: 13,
                marginBottom: 10,
            }}
            >
            Relations
            </div>

            {selectedEntities.every(
            (entity) =>
                !entity.relations ||
                entity.relations.length === 0
            ) && (
            <div
                style={{
                color: '#888',
                fontSize: 13,
                }}
            >
                沒有 Relation。
            </div>
            )}

            {selectedEntities.flatMap((entity) =>
            (entity.relations || []).map(
                (relation, relationIndex) => (
                <div
                    key={`${entity.sourceTable}-${relationIndex}`}
                    style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 10,
                    padding: 12,
                    marginBottom: 8,
                    background: '#fafafa',
                    border: '1px solid #eee',
                    borderRadius: 8,
                    }}
                >
                    <strong>
                    {entity.entity}
                    </strong>

                    <span style={{ color: '#888' }}>
                    ──[
                    {relation.relationshipType}
                    ]──→
                    </span>

                    <strong>
                    {relation.targetEntity}
                    </strong>

                    <span
                    style={{
                        marginLeft: 'auto',
                        color: '#999',
                        fontSize: 12,
                    }}
                    >
                    {relation.foreignKey}
                    {' → '}
                    {relation.targetKey}
                    </span>
                </div>
                )
            )
            )}
        </Card>

        {/* ==========================================
            Mapping Detail Preview
        ========================================== */}
        <Card title="Mapping Preview">
            {selectedEntities.map((entity) => (
            <div
                key={mappingKey(entity)}
                style={{
                border: '1px solid #eee',
                borderRadius: 10,
                marginBottom: 16,
                overflow: 'hidden',
                }}
            >
                <div
                style={{
                    padding: 12,
                    background: '#f7f7f7',
                    fontWeight: 700,
                }}
                >
                {entity.sourceTable}
                {' → '}
                {entity.entity}
                </div>

                <table
                style={{
                    width: '100%',
                    borderCollapse: 'collapse',
                    fontSize: 13,
                }}
                >
                <thead>
                    <tr
                    style={{
                        textAlign: 'left',
                    }}
                    >
                    <th style={{ padding: 9 }}>
                        Source Column
                    </th>

                    <th style={{ padding: 9 }}>
                        Semantic Property
                    </th>

                    <th style={{ padding: 9 }}>
                        Type
                    </th>
                    </tr>
                </thead>

                <tbody>
                    {entity.properties.map(
                    (property) => (
                        <tr
                        key={property.column}
                        style={{
                            borderTop:
                            '1px solid #eee',
                        }}
                        >
                        <td style={{ padding: 9 }}>
                            {property.column}
                        </td>

                        <td style={{ padding: 9 }}>
                            {property.property}
                        </td>

                        <td style={{ padding: 9 }}>
                            {property.type}
                        </td>
                        </tr>
                    )
                    )}
                </tbody>
                </table>
            </div>
            ))}
        </Card>

        {/* ==========================================
            YAML Preview
        ========================================== */}
        <Card title="進階設定預覽">
            {selectedEntities.map((entity) => {
            const preview = {
                entity: entity.entity,

                label: entity.label,

                source: {
                node_label: entity.nodeLabel,
                },
                ...(entity.displayProperty ? { display_property: entity.displayProperty } : {}),

                ingestion: {
                source_type: entity.sourceType,
                source_table: entity.sourceTable,
                primary_key: entity.primaryKey,
                ...(entity.sourceId ? { source_id: entity.sourceId } : {}),
                },

                properties:
                Object.fromEntries(
                    entity.properties.map(
                    (property) => [
                        property.property,
                        {
                        column: property.column,
                        type: property.type,
                        ...(property.label ? { label: property.label } : {}),
                        ...(property.searchable !== undefined ? { searchable: property.searchable } : {}),
                        vocabulary_index: !!property.vocabularyIndex,
                        },
                    ]
                    )
                ),

                relations:
                Object.fromEntries(
                    (entity.relations || []).map(
                    (relation) => [
                        relation.name,
                        {
                        label:
                            relation.label,

                        relationship_type:
                            relation.relationshipType,

                        ingestion: {
                            foreign_key:
                            relation.foreignKey,

                            target_key:
                            relation.targetKey,
                        },

                        target: {
                            entity:
                            relation.targetEntity,
                        },

                        display: {
                            property:
                            relation.displayProperty,
                        },
                        },
                    ]
                    )
                ),
            };

            return (
                <div
                key={mappingKey(entity)}
                style={{
                    marginBottom: 18,
                }}
                >
                <div
                    style={{
                    fontWeight: 600,
                    marginBottom: 8,
                    }}
                >
                    {entity.entity}.yaml
                </div>

                <pre
                    style={{
                    margin: 0,
                    padding: 14,
                    overflowX: 'auto',
                    background: '#111827',
                    color: '#e5e7eb',
                    borderRadius: 8,
                    fontSize: 12,
                    lineHeight: 1.5,
                    }}
                >
                    {JSON.stringify(
                    preview,
                    null,
                    2
                    )}
                </pre>
                </div>
            );
            })}
        </Card>
        </>
    );
    }

    if (step === 5) {
    const selectedEntities = entities.filter(
        (entity) =>
        selectedTables.includes(mappingKey(entity))
    );
    const visibleSourceNames = [...new Set(selectedEntities.map((entity) => {
      const source = sources.find((item) => item.id === entity.sourceId);
      return source?.name || (entity.sourceType === 'uploaded_file' ? '上傳檔案' : entity.sourceType || sourceType);
    }))];

    return (
        <Card title="確認並發布資料模型">
        <div
            style={{
            marginBottom: 16,
            fontSize: 13,
            color: '#666',
            }}
        >
            將儲存並發布目前設定。圖譜會從來源即時投影，不會複製或修改原始資料。
        </div>

        <div
            style={{
            marginBottom: 18,
            padding: 14,
            background: '#f7f7f7',
            borderRadius: 8,
            }}
        >
            <div
            style={{
                fontWeight: 600,
                marginBottom: 8,
            }}
            >
            你即將建立的資料模型
            </div>

            <div style={{ fontSize: 13, marginBottom: 4 }}>
            名稱：{knowledgeName}
            </div>

            <div style={{ fontSize: 13, marginBottom: 4 }}>
            資料來源：{visibleSourceNames.join('、') || (sourceId ? (sources.find((source) => source.id === sourceId)?.name || sourceType) : `${sourceType}（本次使用）`)}
            </div>

            <div style={{ fontSize: 13, marginBottom: 4 }}>
            模式：唯讀圖譜投影（不修改原始資料）
            </div>

            <div style={{ fontSize: 13 }}>
            Entities：{selectedEntities.length}
            </div>
        </div>

        {fixedProjectId && <div style={{ marginBottom: 18, padding: 14, border: '1px solid #d8dee8', borderRadius: 8 }}>
          <label style={{ display: 'flex', gap: 9, alignItems: 'flex-start' }}>
            <input type="checkbox" checked={saveToResourceLibrary} onChange={(event) => setSaveToResourceLibrary(event.target.checked)} />
            <span><strong>同時保存至資源庫</strong><small style={{ display: 'block', color: '#667085', marginTop: 3 }}>保存 Mapping 和不含密碼的來源描述，稍後可套用到其他專案。</small></span>
          </label>
          {saveToResourceLibrary && <label style={{ display: 'block', margin: '12px 0 0 27px' }}>可見範圍<select value={resourceVisibilityScope} onChange={(event) => setResourceVisibilityScope(event.target.value)} style={{ display: 'block', marginTop: 5 }}><option value="private">私人（只有我和管理者）</option><option value="project">此專案成員</option><option value="organization">組織內所有登入使用者</option></select></label>}
        </div>}
        {resourceSaveError && <div role="alert" style={{ marginBottom: 12, color: '#993c1d' }}>{resourceSaveError} <button onClick={async () => { try { await savePublishedResource(); } catch (error) { setResourceSaveError(`保存失敗：${error.message}`); } }}>重試保存</button></div>}

        <div
            style={{
            display: 'flex',
            gap: 10,
            marginBottom: 16,
            }}
        >
            <button
            onClick={startBuild}
            disabled={
                publishing ||
                job?.status === 'running' ||
                job?.status === 'pending'
            }
            style={{
                background:
                job?.status === 'running' ||
                job?.status === 'pending'
                    ? '#aaa'
                    : '#185fa5',

                color: 'white',
                border: 'none',
                borderRadius: 8,
                padding: '10px 18px',

                cursor:
                job?.status === 'running' ||
                job?.status === 'pending'
                    ? 'not-allowed'
                    : 'pointer',

                fontWeight: 600,
            }}
            >
            {publishing || job?.status === 'running' ||
            job?.status === 'pending'
                ? '發布中...'
                : '驗證並發布'}
            </button>
        </div>

        {buildError && (
            <div
            style={{
                background: '#faece7',
                color: '#993c1d',
                padding: 12,
                borderRadius: 8,
                marginBottom: 14,
            }}
            >
            {buildError}
            </div>
        )}
        {validation && (
          <div style={{ marginBottom: 16, padding: 12, borderRadius: 8, background: validation.valid ? '#eaf7ef' : '#faece7', color: validation.valid ? '#0f6e56' : '#993c1d', fontSize: 13 }}>
            <strong>{validation.valid ? '✓ Mapping 驗證通過' : 'Mapping 驗證失敗'}</strong>
            {validation.errors?.map((item) => <div key={item}>• {item}</div>)}
            {validation.warnings?.map((item) => <div key={item} style={{ color: '#8a5a00' }}>⚠ {item}</div>)}
          </div>
        )}
        {preview && <div style={{ marginBottom: 16, padding: 12, border: '1px solid #d8d8d8', borderRadius: 8, fontSize: 13 }}><strong>投影預覽</strong>{preview.entities.map((item) => { const duplicates = item.duplicate_primary_keys; const hasQualityIssues = item.missing_primary_key_samples.length > 0 || item.relations.some((relation) => relation.unmatched_samples.length) || duplicates?.duplicate_key_count; return <div key={item.entity} style={{ marginTop: 8 }}><b>{item.entity}</b>：可投影 {item.nodes} 節點，跳過 {item.skipped_missing_primary_key}；{duplicates?.duplicate_key_count > 0 && <span style={{ color: '#8a5a00' }}> ⚠ 重複主鍵 {duplicates.duplicate_key_count} 組（多出 {duplicates.duplicate_row_count} 筆）</span>}{item.relations.map((relation) => <span key={relation.name}> {relation.name} {relation.matched}/{relation.candidates}（未匹配 {relation.unmatched}）</span>)}{hasQualityIssues && <details><summary>查看資料品質問題樣本</summary><pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify({ missing_primary_key: item.missing_primary_key_samples, duplicate_primary_keys: duplicates?.samples || [], unmatched_relations: item.relations.filter((relation) => relation.unmatched_samples.length).map((relation) => ({ relation: relation.name, rows: relation.unmatched_samples })) }, null, 2)}</pre></details>}</div>; })}</div>}

        {job && (
            <>
            <div
                style={{
                marginBottom: 12,
                padding: 12,
                borderRadius: 8,
                background:
                    job.status === 'done'
                    ? '#eaf7ef'
                    : job.status === 'failed'
                    ? '#faece7'
                    : '#eef4fb',
                }}
            >
                Status：
                <strong style={{ marginLeft: 6 }}>
                {job.status}
                </strong>
            </div>

            {job.logs?.length > 0 && (
                <div
                style={{
                    background: '#111827',
                    color: '#e5e7eb',
                    borderRadius: 8,
                    padding: 14,
                }}
                >
                <div
                    style={{
                    fontWeight: 600,
                    marginBottom: 10,
                    }}
                >
                    Build Logs
                </div>

                {job.logs.map(
                    (log, index) => (
                    <div
                        key={index}
                        style={{
                        fontSize: 13,
                        padding: '6px 0',
                        borderBottom:
                            index === job.logs.length - 1
                            ? 'none'
                            : '1px solid #374151',
                        }}
                    >
                        <strong>
                        {log.step}
                        </strong>

                        {' — '}

                        {log.message}
                    </div>
                    )
                )}
                </div>
            )}

            {job.status === 'done' && job.result && (
                <div style={{ marginTop: 14, padding: 14, border: '1px solid #b7dfc5', borderRadius: 8, fontSize: 13 }}>
                    <strong>發布報告（{job.result.mode === 'projection' ? '唯讀圖譜投影' : job.result.mode}）</strong>
                    {job.result.data_quality_note && <div className="muted" style={{ marginTop: 6 }}>{job.result.data_quality_note}</div>}
                    {job.result.entities?.map((item) => <div key={item.entity} style={{ marginTop: 7 }}>{item.entity}：新增 {item.created}，更新 {item.updated}，未變更 {item.unchanged}，跳過 {item.skipped_missing_primary_key}{item.deletion_candidates ? `，清理候選 ${item.deletion_candidates}` : ''}</div>)}
                    {job.result.relations?.map((item, index) => <div key={`${item.entity}-${item.relation}-${index}`} style={{ marginTop: 4, color: '#555' }}>{item.entity}.{item.relation}：處理 {item.processed} 筆</div>)}
                    {job.result.data_quality?.filter((item) => item.duplicate_primary_keys?.duplicate_key_count).map((item) => <div key={item.entity} style={{ marginTop: 4, color: '#8a5a00' }}>⚠ {item.entity}：重複主鍵 {item.duplicate_primary_keys.duplicate_key_count} 組（多出 {item.duplicate_primary_keys.duplicate_row_count} 筆）</div>)}
                </div>
            )}

            {job.status === 'done' && (
                <div
                style={{
                    marginTop: 14,
                    padding: 14,
                    background: '#eaf7ef',
                    borderRadius: 8,
                    color: '#23633c',
                }}
                >
                ✓ Mapping 已發布，可前往知識圖譜探索資料
                </div>
            )}

            {job.status === 'failed' && (
                <div
                style={{
                    marginTop: 14,
                    padding: 14,
                    background: '#faece7',
                    borderRadius: 8,
                    color: '#993c1d',
                }}
                >
                ✕ Mapping 發布失敗
                </div>
            )}
            </>
        )}
        </Card>
    );
    }
  }
  return (
    <div
      style={{
        flex: 1,
        height: '100vh',
        overflowY: 'auto',
        background: '#fafafa',
      }}
    >
      <div
        style={{
          maxWidth: 980,
          margin: '0 auto',
          padding: '30px 28px 60px',
        }}
      >
        <div style={{ marginBottom: 24 }}>
          <h1 style={{ margin: 0, fontSize: 24 }}>來源與欄位設定</h1>
          <div style={{ color: '#777', marginTop: 6, fontSize: 14 }}>
            連接來源、選擇資料，再定義你的資料類型與欄位。
          </div>
        </div>

        {hasRestoredDraft && <div role="status" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 16, padding: '10px 12px', border: '1px solid #b2ddff', borderRadius: 8, background: '#eff8ff', color: '#1849a9', fontSize: 13 }}>
          <span>已恢復此專案上次的建置草稿；切換步驟或離開頁面後再回來，設定仍會保留。</span>
          <button onClick={clearBuildDraft} style={{ flexShrink: 0, border: '1px solid #84adff', borderRadius: 6, padding: '5px 9px', color: '#1849a9', background: '#fff', cursor: 'pointer' }}>清除草稿</button>
        </div>}

        <div
          style={{
            display: 'flex',
            gap: 8,
            marginBottom: 24,
            flexWrap: 'wrap',
          }}
        >
          {steps.map((label, index) => (
            <button
              key={label}
              onClick={() => goToStep(index)}
              style={{
                border:
                  step === index
                    ? '1px solid #185fa5'
                    : '1px solid #ddd',
                background:
                  step === index ? '#e6f1fb' : '#fff',
                color: step === index ? '#185fa5' : '#555',
                borderRadius: 20,
                padding: '7px 12px',
                cursor: 'pointer',
                fontSize: 13,
              }}
            >
              {index + 1}. {label}
            </button>
          ))}
        </div>

        <BuildStatusOverview
          buildSources={buildSources}
          schema={schema}
          schemaError={schemaError}
          sourceId={sourceId}
          sourceType={sourceType}
          sourcePath={sourcePath}
          googleSheetsConfig={googleSheetsConfig}
          postgresConfig={postgresConfig}
          httpJsonConfig={httpJsonConfig}
          knowledgeName={knowledgeName}
          sources={sources}
          selectedTables={selectedTables}
          entities={entities}
          validation={validation}
        />

        {renderStep()}

        <div
          style={{
            display: 'flex',
            justifyContent: 'space-between',
            marginTop: 12,
          }}
        >
          <button
            onClick={() => goToStep(Math.max(0, step - 1))}
            disabled={step === 0}
            style={{
              border: '1px solid #ddd',
              background: '#fff',
              borderRadius: 8,
              padding: '9px 15px',
              cursor: step === 0 ? 'default' : 'pointer',
            }}
          >
            上一步
          </button>

          {step < steps.length - 1 && (
            <button
              disabled={(step === 0 && !buildSources.some((item) => item.status !== 'error')) || (step === 1 && !selectedTables.length)}
              onClick={() => goToStep(Math.min(steps.length - 1, step + 1))}
              style={{
                border: 'none',
                background: '#185fa5',
                color: 'white',
                borderRadius: 8,
                padding: '9px 16px',
                cursor: 'pointer',
              }}
            >
              下一步
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
