import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiUrl } from '../config';
import { authenticatedFetch, formatApiError, invalidateProjectView } from '../api';
import { confirmDialog } from '../feedback';

import { toPascalCase, mapColumnType, mappingKey, steps, readBuildDraft, restoredSelectionKeys } from './build/buildModel';
import { BuildStatusOverview } from './build/BuildParts';
import { SourceStep, TableSelectionStep, EntityFieldsStep, RelationsStep, ReviewStep, PublishStep } from './build/BuildSteps';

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
      .then((response) => response.ok ? response.json() : Promise.reject(new Error('無法載入對應設定範本')))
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
            apiUrl(`/builder/build/${encodeURIComponent(jobId)}?project_id=${encodeURIComponent(projectId)}`)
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
    }, [jobId, projectId, fixedProjectId, navigate, saveToResourceLibrary, resourceVisibilityScope, knowledgeName]);

async function recommendVocabularyFields() {
  const selected = entities.filter((entity) => selectedTables.includes(mappingKey(entity)));
  if (!selected.length) return;
  const tables = selected.map((entity) => ({ kind: 'source', source_id: entity.sourceId || sourceId, table: entity.sourceTable }));
  if (tables.some((item) => !item.source_id)) {
    setVocabularyRecommendationMessage('請先儲存並驗證資料來源，再產生詞彙欄位建議。');
    return;
  }
  setVocabularyRecommendationBusy(true);
  setVocabularyRecommendationMessage('AI 正在參照本次選取的資料表與既有對應設定分析詞彙欄位…');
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

    // 對應設定必須在驗證與預覽之前儲存；並以本次選取的資料表完整
    // 取代舊 draft，避免切換資料來源後留下過期的資料表對應設定。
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
      throw new Error(`儲存對應設定失敗：${await mappingRes.text() || `HTTP ${mappingRes.status}`}`);
    }

    const validationRes = await authenticatedFetch(apiUrl(`/builder/projects/${projectId}/validate-mappings`), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_path: sourcePath || null, source_id: activeSourceId, project_id: projectId, validation_scope: 'affected', entity_names: selectedEntities.map((entity) => entity.entity) }),
    });
    if (!validationRes.ok) {
      throw new Error(await validationRes.text() || `驗證對應設定失敗（HTTP ${validationRes.status}）`);
    }
    const validationResult = await validationRes.json();
    setValidation(validationResult);
    if (!validationRes.ok || !validationResult.valid) {
      throw new Error('對應設定驗證失敗，請先修正錯誤。');
    }
    const previewRes = await authenticatedFetch(apiUrl(`/builder/projects/${projectId}/build-preview`), {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ source_path: sourcePath || null, source_id: activeSourceId, project_id: projectId, validation_scope: 'affected', entity_names: selectedEntities.map((entity) => entity.entity) }),
    });
    if (!previewRes.ok) throw new Error(await previewRes.text());
    const previewResult = await previewRes.json();
    setPreview(previewResult);
    if (!(await confirmDialog({ title: '預覽完成，要繼續發布嗎？', message: `將建立 ${previewResult.entities.reduce((sum, item) => sum + item.nodes, 0)} 個節點。`, confirmLabel: '繼續發布' }))) return;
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
    const StepComponent = [SourceStep, TableSelectionStep, EntityFieldsStep, RelationsStep, ReviewStep, PublishStep][step];
    return StepComponent ? <StepComponent {...{ addHttpOpenApiResource, buildError, buildSources, entities, existingMappings, fixedProjectId, generatingDescriptionEntity, googleSheetsConfig, httpJsonConfig, httpOpenApiOperations, httpOpenApiPath, importHttpOpenApi, job, knowledgeName, loadSchema, mappingTemplates, postgresConfig, preview, projectId, projects, publishing, recommendVocabularyFields, resourceSaveError, resourceVisibilityScope, savePublishedResource, saveSourceProfile, saveToResourceLibrary, schema, schemaError, schemaLoading, selectedTables, selectedTemplateId, setBuildError, setBuildSources, setEntities, setGeneratingDescriptionEntity, setGoogleSheetsConfig, setHttpJsonConfig, setHttpOpenApiPath, setKnowledgeName, setPostgresConfig, setProjectId, setResourceSaveError, setResourceVisibilityScope, setSaveToResourceLibrary, setSchema, setSchemaError, setSelectedTables, setSelectedTemplateId, setSourceId, setSourcePath, setSourceType, sourceId, sourcePath, sourceSaving, sourceType, sources, startBuild, step, validation, vocabularyRecommendationBusy, vocabularyRecommendationMessage }} /> : null;
  }
  return (
    <div className="build-wizard">
      <div className="build-wizard-inner">
        {hasRestoredDraft && <div role="status" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 12, marginBottom: 16, padding: '10px 12px', border: '1px solid color-mix(in srgb, var(--accent) 28%, var(--surface))', borderRadius: 8, background: 'var(--accent-soft)', color: 'var(--accent-strong)', fontSize: 13 }}>
          <span>已恢復此專案上次的建置草稿；切換步驟或離開頁面後再回來，設定仍會保留。</span>
          <button onClick={clearBuildDraft} style={{ flexShrink: 0, border: '1px solid var(--accent)', borderRadius: 6, padding: '5px 9px', color: 'var(--accent-strong)', background: 'var(--surface)', cursor: 'pointer' }}>清除草稿</button>
        </div>}

        <ol className="wizard-stepper" aria-label="設定步驟">
          {steps.map((label, index) => (
            <li key={label} className={step === index ? 'current' : index < step ? 'done' : ''}>
              <button type="button" onClick={() => goToStep(index)} aria-current={step === index ? 'step' : undefined}>
                <span className="wizard-step-index" aria-hidden="true">{index < step ? '✓' : index + 1}</span>
                <span className="wizard-step-label">{label}</span>
              </button>
            </li>
          ))}
        </ol>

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

        <div className="wizard-footer">
          <button type="button" onClick={() => goToStep(Math.max(0, step - 1))} disabled={step === 0}>
            上一步
          </button>
          <span className="wizard-footer-progress">第 {step + 1} / {steps.length} 步</span>
          {step < steps.length - 1 ? (
            <button
              type="button"
              className="primary"
              disabled={(step === 0 && !buildSources.some((item) => item.status !== 'error')) || (step === 1 && !selectedTables.length)}
              title={step === 0 && !buildSources.some((item) => item.status !== 'error') ? '請先連線至少一個可用的資料來源' : step === 1 && !selectedTables.length ? '請先勾選至少一張資料表' : undefined}
              onClick={() => goToStep(Math.min(steps.length - 1, step + 1))}
            >
              下一步
            </button>
          ) : <span />}
        </div>
      </div>
    </div>
  );
}
