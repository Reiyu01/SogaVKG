import { Card, Input, HelpTip } from './BuildParts';
import { applyMappingTemplate, mappingKey, applyEntityTemplate } from './buildModel';
import { authenticatedFetch } from '../../api';
import { apiUrl } from '../../config';

// Each step of the add / connect data wizard. BuildPage owns all state and passes it down.

export function SourceStep({ addHttpOpenApiResource, buildSources, fixedProjectId, googleSheetsConfig, httpJsonConfig, httpOpenApiOperations, httpOpenApiPath, importHttpOpenApi, knowledgeName, loadSchema, postgresConfig, projectId, projects, saveSourceProfile, schema, schemaError, schemaLoading, setBuildSources, setEntities, setGoogleSheetsConfig, setHttpJsonConfig, setHttpOpenApiPath, setKnowledgeName, setPostgresConfig, setProjectId, setSchema, setSchemaError, setSelectedTables, setSourceId, setSourcePath, setSourceType, sourceId, sourcePath, sourceSaving, sourceType, sources }) {
    return (
        <>
        <Card title="基本設定">
            <Input
            label="這份資料模型的名稱"
            help="用來辨識這次建模工作；不會修改原始資料。"
            value={knowledgeName}
            onChange={setKnowledgeName}
            />

            {!fixedProjectId && <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: 'var(--muted)' }}>
              專案
              <select value={projectId || ''} onChange={(event) => { setProjectId(event.target.value || null); setSourceId(null); }} style={{ display: 'block', width: '100%', marginTop: 6, padding: '9px 11px', border: '1px solid var(--border)', borderRadius: 7 }}>
                <option value="">請先選擇專案</option>
                {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
              </select>
            </label>}
            {sources.length > 0 && (
              <label style={{ display: 'block', marginBottom: 18, fontSize: 13, color: 'var(--muted)' }}>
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
                }} style={{ display: 'block', width: '100%', marginTop: 6, padding: '9px 11px', border: '1px solid var(--border)', borderRadius: 7 }}>
                  <option value="">新增或本次臨時使用資料來源</option>
                  {sources.filter((source) => source.active).map((source) => <option key={source.id} value={source.id}>{source.name}（{source.source_type === 'uploaded_file' ? '系統上傳檔' : source.source_type === 'prepared_dataset' ? '已整理資料集' : source.source_type === 'http_json' ? 'HTTP JSON API' : source.source_type}）</option>)}
                </select>
                <div style={{ marginTop: 5, color: 'var(--muted)', fontSize: 12 }}>選擇後按「連線並讀取結構」，再選擇要建模的資料表。</div>
              </label>
            )}

            {sourceType !== 'uploaded_file' && sourceType !== 'prepared_dataset' && <>
            <div
            style={{
                fontSize: 13,
                color: 'var(--muted)',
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
                        ? '1px solid var(--accent)'
                        : '1px solid var(--border)',

                    background:
                    sourceType === type
                        ? 'var(--accent-soft)'
                        : 'var(--surface)',

                    color:
                    sourceType === type
                        ? 'var(--accent-strong)'
                        : 'var(--text)',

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
                disabled={sourceSaving || !sourcePath.trim()} className="wizard-inline-action"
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
            <p style={{ marginTop: -6, color: 'var(--muted)', fontSize: 12 }}>密碼會由平台加密後儲存於資料庫，API 不會回傳密碼。若已選取既有來源且不更換密碼，可留白。</p>
            <button onClick={saveSourceProfile} disabled={sourceSaving || !postgresConfig.host || !postgresConfig.database || !postgresConfig.username || (!postgresConfig.credential_ref && !postgresConfig.password && !sourceId)} className="wizard-inline-action">{sourceSaving ? '儲存中...' : sourceId ? '更新資料來源' : '儲存為資料來源'}</button>
            </>}

            {sourceType === 'google_sheets' && <>
            <Input label="Google 試算表／Drive Excel 檔案 ID" value={googleSheetsConfig.spreadsheet_id} onChange={(value) => setGoogleSheetsConfig({ ...googleSheetsConfig, spreadsheet_id: value })} />
            {!sourceId && sources.some((item) => item.source_type === 'google_sheets' && item.credential_configured) && <label style={{ display: 'block', marginBottom: 12 }}>共用已保存的 Google 憑證（選填）<select value={googleSheetsConfig.credential_source_id || ''} onChange={(event) => setGoogleSheetsConfig((current) => ({ ...current, credential_source_id: event.target.value, credential_ref: '', service_account_json: '' }))}><option value="">不共用已保存憑證</option>{sources.filter((item) => item.source_type === 'google_sheets' && item.credential_configured).map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></label>}
            {googleSheetsConfig.credential_source_id ? <p style={{ marginTop: -4, color: 'var(--muted)', fontSize: 13 }}>此試算表會使用所選資料來源已加密保存的憑證。</p> : <>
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
            <p style={{ marginTop: -6, color: 'var(--muted)', fontSize: 12 }}>憑證會加密儲存於平台資料庫。支援原生 Google 試算表與 Drive Excel；請將檔案分享給 Service Account 的 email。</p>
            <button onClick={saveSourceProfile} disabled={sourceSaving || !googleSheetsConfig.spreadsheet_id || (!googleSheetsConfig.credential_ref && !googleSheetsConfig.service_account_json && !googleSheetsConfig.credential_source_id && !sourceId)} className="wizard-inline-action">{sourceSaving ? '儲存中...' : sourceId ? '更新資料來源' : '儲存為資料來源'}</button>
            </>}

            {sourceType === 'http_json' && <>
              <Input label="來源名稱" value={httpJsonConfig.name} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, name: value }))} />
              <Input label="HTTPS Base URL" help="僅支援公開 HTTPS API；本機與私有網路位址會被拒絕。" value={httpJsonConfig.base_url} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, base_url: value }))} />
              <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: 'var(--muted)' }}>驗證方式<select value={httpJsonConfig.auth_type} onChange={(event) => setHttpJsonConfig((current) => ({ ...current, auth_type: event.target.value, api_token: '', api_username: '', api_password: '' }))} style={{ display: 'block', width: '100%', boxSizing: 'border-box', marginTop: 6, padding: '9px 11px', border: '1px solid var(--border)', borderRadius: 7 }}><option value="none">無驗證</option><option value="bearer">Bearer Token</option><option value="api_key">API Key 標頭</option><option value="basic">Basic 帳密</option></select></label>
              {httpJsonConfig.auth_type === 'bearer' && <Input label="Bearer Token" type="password" value={httpJsonConfig.api_token} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_token: value }))} />}
              {httpJsonConfig.auth_type === 'api_key' && <><Input label="API Key 標頭名稱" value={httpJsonConfig.api_key_header} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_key_header: value }))} /><Input label="API Key" type="password" value={httpJsonConfig.api_token} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_token: value }))} /></>}
              {httpJsonConfig.auth_type === 'basic' && <><Input label="API 帳號" value={httpJsonConfig.api_username} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_username: value }))} /><Input label="API 密碼" type="password" value={httpJsonConfig.api_password} onChange={(value) => setHttpJsonConfig((current) => ({ ...current, api_password: value }))} /></>}
              <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: 'var(--muted)' }}>匯入 OpenAPI 3.0／3.1 規格（選填）<input type="file" accept=".json,.yaml,.yml,application/json,text/yaml" onChange={(event) => importHttpOpenApi(event.target.files?.[0])} style={{ display: 'block', marginTop: 6 }} /></label>
              {httpOpenApiOperations.some((item) => item.can_list !== false) && <div style={{ display: 'flex', gap: 8, alignItems: 'end', marginBottom: 14, flexWrap: 'wrap' }}><label style={{ flex: '1 1 280px', fontSize: 13, color: 'var(--muted)' }}>選擇 GET 端點<select value={httpOpenApiPath} onChange={(event) => setHttpOpenApiPath(event.target.value)} style={{ display: 'block', width: '100%', boxSizing: 'border-box', marginTop: 6, padding: '9px 11px', border: '1px solid var(--border)', borderRadius: 7 }}><option value="">選擇規格中的端點</option>{httpOpenApiOperations.filter((operation) => operation.can_list !== false).map((operation) => <option key={`${operation.path}:${operation.operation_id}`} value={operation.path}>{operation.summary} · {operation.path}</option>)}</select></label><button type="button" disabled={!httpOpenApiPath} onClick={addHttpOpenApiResource}>加入 GET 端點</button></div>}
              <label style={{ display: 'block', marginBottom: 14, fontSize: 13, color: 'var(--muted)' }}>API 資源設定（JSON；每個資源會成為一張資料表）<textarea rows="12" value={httpJsonConfig.resources_json} onChange={(event) => setHttpJsonConfig((current) => ({ ...current, resources_json: event.target.value }))} placeholder={'[{"name":"assets","path":"/v1/assets","records_path":"data.items","pagination":{"type":"offset","page_size":100,"max_pages":20},"filter_params":{"asset_code":"code"}}]'} style={{ display: 'block', width: '100%', boxSizing: 'border-box', marginTop: 6, padding: '10px 12px', border: '1px solid var(--border)', borderRadius: 7, fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace', fontSize: 12 }} /></label>
              <p style={{ marginTop: -4, color: 'var(--muted)', fontSize: 12 }}>只呼叫唯讀 GET。Token、API Key 與密碼會加密保存，不會寫進 Mapping 或瀏覽器草稿。可在資源 JSON 設定 records_path、分頁、固定參數及欄位查詢參數。</p>
              <button onClick={saveSourceProfile} disabled={sourceSaving || !httpJsonConfig.base_url.trim() || !httpJsonConfig.resources_json.trim()} className="wizard-inline-action">{sourceSaving ? '儲存中...' : sourceId ? '更新資料來源' : '儲存為資料來源'}</button>
            </>}

            {/* 尚未支援的資料來源 */}
            {sourceType !== 'sqlite' && sourceType !== 'postgresql' && sourceType !== 'google_sheets' && sourceType !== 'http_json' && sourceType !== 'uploaded_file' && sourceType !== 'prepared_dataset' && (
            <div
                style={{
                padding: 12,
                background: 'var(--surface-subtle)',
                borderRadius: 8,
                color: 'var(--muted)',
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
            className="primary wizard-inline-action"
            >
            {schemaLoading
                ? '讀取中...'
                : '連線並讀取 Schema'}
            </button>

            {buildSources.length > 0 && <section aria-label="本次建置的資料來源"><h4>本次建置的資料來源</h4><ul>{buildSources.map((item) => <li key={item.id}>{item.name} · {item.status === 'error' ? `連線失敗：${item.error}` : `已連線（${item.schema?.tables?.length || 0} 張表）`} <button type="button" onClick={() => { const source = sources.find((entry) => entry.id === item.id); if (!source) return; setSourceId(source.id); setSourceType(source.source_type); setSourcePath(source.config.path || ''); setSchema(item.schema); setSchemaError(item.error || null); if (source.source_type === 'postgresql') setPostgresConfig({ host: source.config.host || '', port: String(source.config.port || 5432), database: source.config.database || '', username: source.config.username || '', credential_ref: source.config.credential_ref || '', password: '' }); if (source.source_type === 'google_sheets') setGoogleSheetsConfig({ spreadsheet_id: source.config.spreadsheet_id || '', credential_ref: source.config.credential_ref || '', service_account_json: '' }); if (source.source_type === 'http_json') setHttpJsonConfig({ name: source.name, base_url: source.config.base_url || '', auth_type: source.config.auth_type || 'none', api_key_header: source.config.api_key_header || 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify(source.config.resources || [], null, 2) }); }}>編輯／重新驗證</button> <button type="button" onClick={() => { setBuildSources((current) => current.filter((source) => source.id !== item.id)); if (sourceId === item.id) { setSourceId(null); setSchema(null); setSchemaError(null); setSourcePath(''); setPostgresConfig({ host: '', port: '5432', database: '', username: '', credential_ref: '', password: '' }); setGoogleSheetsConfig({ spreadsheet_id: '', credential_ref: '', credential_source_id: '', service_account_json: '' }); setHttpJsonConfig({ name: '', base_url: '', auth_type: 'none', api_key_header: 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify([{ name: 'records', path: '/v1/records', records_path: 'data', pagination: { type: 'auto', page_size: 50, max_pages: 100 }, params: {}, filter_params: {}, api_parameters: [] }], null, 2) }); } setEntities((current) => current.filter((entity) => entity.sourceId !== item.id)); setSelectedTables((current) => current.filter((key) => !key.startsWith(`${item.id}::`))); }}>移除</button></li>)}</ul></section>}
            <button type="button" className="wizard-inline-action" onClick={() => { setSourceId(null); setSchema(null); setSchemaError(null); setSourcePath(''); setPostgresConfig({ host: '', port: '5432', database: '', username: '', credential_ref: '', password: '' }); setGoogleSheetsConfig({ spreadsheet_id: '', credential_ref: googleSheetsConfig.credential_ref, credential_source_id: sourceType === 'google_sheets' ? sourceId : '', service_account_json: '' }); setHttpJsonConfig({ name: '', base_url: '', auth_type: 'none', api_key_header: 'X-API-Key', api_token: '', api_username: '', api_password: '', resources_json: JSON.stringify([{ name: 'records', path: '/v1/records', records_path: 'data', pagination: { type: 'auto', page_size: 50, max_pages: 100 }, params: {}, filter_params: {}, api_parameters: [] }], null, 2) }); }}>{sourceType === 'google_sheets' ? '＋ 新增試算表' : '＋ 新增資料來源'}</button>
            {/* 成功 */}
            {schema && (
            <div
                style={{
                marginTop: 14,
                padding: 12,
                background: 'var(--success-soft)',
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

export function TableSelectionStep({ buildSources, entities, existingMappings, mappingTemplates, schema, selectedTables, selectedTemplateId, setEntities, setSelectedTables, setSelectedTemplateId, sourceId }) {
    return (
        <Card title="選擇資料表">
        {!schema && !buildSources.length && (
            <div
            style={{
                padding: 14,
                borderRadius: 8,
                background: 'var(--surface-subtle)',
                color: 'var(--muted)',
            }}
            >
            尚未載入 Schema，請先回到「資料來源」步驟連線。
            </div>
        )}

        {mappingTemplates.length > 0 && <label style={{ display: 'block', marginBottom: 16, padding: 12, borderRadius: 8, background: 'var(--surface-subtle)', fontSize: 13 }}>
          套用語意範本（選用）
          <select value={selectedTemplateId} onChange={(event) => {
            const id = event.target.value;
            setSelectedTemplateId(id);
            const template = mappingTemplates.find((item) => item.id === id);
            if (template) setEntities((current) => applyMappingTemplate(current, template, existingMappings));
          }} style={{ display: 'block', width: '100%', marginTop: 6, padding: 9, border: '1px solid var(--border-strong)', borderRadius: 7, background: 'var(--surface)' }}>
            <option value="">選擇範本…</option>
            {mappingTemplates.map((template) => <option key={template.id} value={template.id}>{template.name}</option>)}
          </select>
          <span style={{ display: 'block', marginTop: 6, color: 'var(--muted)' }}>{mappingTemplates.find((item) => item.id === selectedTemplateId)?.description || '範本只提供語意名稱與欄位對應建議；實際資料表與欄位仍由你確認，可在後續步驟修改。'}</span>
        </label>}

        {(buildSources.length ? buildSources.flatMap((source) => (source.schema?.tables || []).map((table, index) => ({ ...table, _sourceId: source.id, _sourceName: source.name, _first: index === 0 }))) : (schema?.tables || []).map((table) => ({ ...table, _sourceId: sourceId }))).map((table) => {
          const tableSourceId = table._sourceId;
          const currentMappedEntity = entities.find((item) => item.sourceTable === table.name && item.sourceId === tableSourceId);
          const usedTemplateEntities = new Set(entities.filter((item) => mappingKey(item) !== mappingKey({ sourceId: tableSourceId, sourceTable: table.name })).map((item) => item.entity));
          return (
            <div
            key={`${tableSourceId}:${table.name}`}
            style={{
                border: '1px solid var(--border)',
                borderRadius: 10,
                padding: 16,
                marginBottom: 16,
                background: 'var(--surface)',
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
                    color: 'var(--subtle)',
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
                }} style={{ marginTop: 8, padding: 6, maxWidth: '100%', border: '1px solid var(--border-strong)', borderRadius: 6, background: 'var(--surface)', fontSize: 12 }}>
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
                    background: 'var(--surface-subtle)',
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
                        borderTop: '1px solid var(--border)',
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
                    borderTop: '1px solid var(--border)',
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
                        color: 'var(--muted)',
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
                    borderTop: '1px solid var(--border)',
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
                            background: 'var(--surface-subtle)',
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
                                '1px solid var(--border)',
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
                                    '1px solid var(--border)',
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

export function EntityFieldsStep({ buildSources, entities, generatingDescriptionEntity, projectId, recommendVocabularyFields, selectedTables, setBuildError, setEntities, setGeneratingDescriptionEntity, sources, vocabularyRecommendationBusy, vocabularyRecommendationMessage }) {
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
                background: 'var(--surface-subtle)',
                borderRadius: 8,
                color: 'var(--muted)',
            }}
            >
            尚未選擇任何資料表，請回到 Schema 步驟至少選擇一個 table。
            </div>
        </Card>
        );
    }

    return (
        <Card title="資料類型與欄位">
        <div style={{ margin: '-4px 0 18px', padding: '10px 12px', borderRadius: 7, background: 'var(--surface-subtle)', color: 'var(--muted)', fontSize: 13 }}>
          各資料表的欄位設定會分別保留。
        </div>
        {selectedEntities.length > 1 && <div className="wizard-entity-toolbar">
          <span>{selectedEntities.length} 個資料類型，點標題可展開或收合。</span>
          <button type="button" className="ghost" onClick={(event) => { event.currentTarget.closest('.build-wizard-inner')?.querySelectorAll('details.wizard-entity').forEach((item) => { item.open = true; }); }}>全部展開</button>
          <button type="button" className="ghost" onClick={(event) => { event.currentTarget.closest('.build-wizard-inner')?.querySelectorAll('details.wizard-entity').forEach((item) => { item.open = false; }); }}>全部收合</button>
        </div>}
        {selectedEntities.map((entity, selectedIndex) => {
            const entityIndex = entities.findIndex(
            (item) =>
                mappingKey(item) === mappingKey(entity)
            );

            return (
            <details
                key={mappingKey(entity)}
                className="wizard-entity"
                open={selectedIndex === 0 || undefined}
            >
                <summary>
                  <span className="wizard-entity-title"><strong>{entity.label || entity.entity || entity.sourceTable}</strong><small>{buildSources.find((source) => source.id === entity.sourceId)?.name || sources.find((source) => source.id === entity.sourceId)?.name || entity.sourceType} / {entity.sourceTable}</small></span>
                  <span className="wizard-entity-meta">{Object.keys(entity.properties || {}).length || ''}{Object.keys(entity.properties || {}).length ? ' 個欄位' : ''}</span>
                </summary>
                <div className="wizard-entity-body">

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
                    color: 'var(--muted)',
                    }}
                >
                    Source Column
                </div>

                <div />

                <div
                    style={{
                    fontSize: 12,
                    color: 'var(--muted)',
                    }}
                >
                    圖譜欄位名稱
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: 'var(--muted)',
                    }}
                >
                    資料格式
                </div>

                <div style={{ fontSize: 12, color: 'var(--muted)' }}>納入詞彙表 <HelpTip>勾選後，系統會保留此欄的原始詞值及來源，供 AI 查詢時找候選值；相似寫法不會自動合併。</HelpTip></div>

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
                            border: '1px solid var(--border)',
                            borderRadius: 7,
                            background: 'var(--surface-subtle)',
                        }}
                        >
                        {property.column}

                        {property.primaryKey && (
                            <span
                            style={{
                                marginLeft: 6,
                                fontSize: 11,
                                color: 'var(--accent)',
                            }}
                            >
                            PK
                            </span>
                        )}
                        </div>

                        <div
                        style={{
                            textAlign: 'center',
                            color: 'var(--subtle)',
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
                            '1px solid var(--border)',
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
                            '1px solid var(--border)',
                            borderRadius: 7,
                            background: 'var(--surface)',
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
            </details>
            );
        })}
        </Card>
    );
    }

export function RelationsStep({ entities, existingMappings, selectedTables, setEntities }) {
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
                background: 'var(--surface-subtle)',
                borderRadius: 8,
                color: 'var(--muted)',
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
                border: '1px solid var(--border)',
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
                    color: 'var(--subtle)',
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
                  style={{ float: 'right', border: '1px solid var(--accent)', borderRadius: 7, padding: '6px 9px', color: 'var(--accent)', background: 'var(--surface)', cursor: 'pointer', fontSize: 12 }}
                >
                  ＋ 新增關係
                </button>
                </div>

                {entity.relations?.length === 0 && <div style={{ padding: 12, borderRadius: 7, background: 'var(--surface-subtle)', color: 'var(--muted)', fontSize: 13 }}>尚未設定關係。若這個資料類型需要連到其他資料，請按右上角「新增關係」。</div>}

                {entity.relations?.map(
                (relation, relationIndex) => (
                    <div
                    key={`${entity.sourceTable}-${relationIndex}`}
                    style={{
                        border: '1px solid var(--border)',
                        borderRadius: 8,
                        padding: 14,
                        marginBottom: 14,
                        background: 'var(--surface-subtle)',
                    }}
                    >
                    <div style={{ position: 'relative', marginBottom: 12, padding: '10px 36px 10px 12px', borderRadius: 7, background: 'var(--accent-soft)', color: 'var(--text)', fontSize: 13 }}>
                      <strong>目前的對應：</strong> {entity.entity}.<code>{relation.foreignKey || '來源欄位'}</code> → {relation.targetEntity || '目標資料類型'}.<code>{relation.targetKey || '唯一編號欄位'}</code>
                      <button
                        onClick={() => {
                          const next = structuredClone(entities);
                          next[entityIndex].relations.splice(relationIndex, 1);
                          setEntities(next);
                        }}
                        aria-label="刪除這個關係"
                        title="刪除這個關係"
                        style={{ position: 'absolute', top: 7, right: 7, width: 24, height: 24, border: 0, borderRadius: '50%', color: 'var(--danger)', background: 'transparent', cursor: 'pointer', fontSize: 19, lineHeight: '22px' }}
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
                            color: 'var(--muted)',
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
                            border: '1px solid var(--border)',
                            borderRadius: 7,
                            background: 'var(--surface)',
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
                        background: 'var(--surface)',
                        fontSize: 13,
                        }}
                    >
                        <strong>使用者看到的關係</strong>

                        <div
                        style={{
                            marginTop: 8,
                            color: 'var(--muted)',
                        }}
                        >
                        每筆 {entity.entity} 的 <code>{relation.foreignKey}</code> 會連到 {relation.targetEntity} 的 <code>{relation.targetKey}</code>。
                        </div>

                        <div
                        style={{
                            marginTop: 4,
                            color: 'var(--subtle)',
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

export function ReviewStep({ entities, selectedTables }) {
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
                background: 'var(--surface-subtle)',
                borderRadius: 8,
                color: 'var(--muted)',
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
                color: 'var(--muted)',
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
                    border: '1px solid var(--accent)',
                    borderRadius: 10,
                    background: 'var(--accent-soft)',
                }}
                >
                <div
                    style={{
                    fontWeight: 700,
                    color: 'var(--accent)',
                    }}
                >
                    {entity.entity}
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: 'var(--muted)',
                    marginTop: 4,
                    }}
                >
                    Table: {entity.sourceTable}
                </div>

                <div
                    style={{
                    fontSize: 12,
                    color: 'var(--muted)',
                    marginTop: 3,
                    }}
                >
                    PK: {entity.primaryKey}
                </div>

                <div
                    style={{
                    marginTop: 10,
                    paddingTop: 8,
                    borderTop: '1px solid var(--border-strong)',
                    fontSize: 12,
                    color: 'var(--muted)',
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
                color: 'var(--subtle)',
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
                    background: 'var(--surface-subtle)',
                    border: '1px solid var(--border)',
                    borderRadius: 8,
                    }}
                >
                    <strong>
                    {entity.entity}
                    </strong>

                    <span style={{ color: 'var(--subtle)' }}>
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
                        color: 'var(--subtle)',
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
                border: '1px solid var(--border)',
                borderRadius: 10,
                marginBottom: 16,
                overflow: 'hidden',
                }}
            >
                <div
                style={{
                    padding: 12,
                    background: 'var(--surface-subtle)',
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
                            '1px solid var(--border)',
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

export function PublishStep({ buildError, entities, fixedProjectId, job, knowledgeName, preview, publishing, resourceSaveError, resourceVisibilityScope, savePublishedResource, saveToResourceLibrary, selectedTables, setResourceSaveError, setResourceVisibilityScope, setSaveToResourceLibrary, sourceId, sourceType, sources, startBuild, validation }) {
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
            color: 'var(--muted)',
            }}
        >
            將儲存並發布目前設定。圖譜會從來源即時投影，不會複製或修改原始資料。
        </div>

        <div
            style={{
            marginBottom: 18,
            padding: 14,
            background: 'var(--surface-subtle)',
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

        {fixedProjectId && <div style={{ marginBottom: 18, padding: 14, border: '1px solid var(--border)', borderRadius: 8 }}>
          <label style={{ display: 'flex', gap: 9, alignItems: 'flex-start' }}>
            <input type="checkbox" checked={saveToResourceLibrary} onChange={(event) => setSaveToResourceLibrary(event.target.checked)} />
            <span><strong>同時保存至資源庫</strong><small style={{ display: 'block', color: 'var(--muted)', marginTop: 3 }}>保存 Mapping 和不含密碼的來源描述，稍後可套用到其他專案。</small></span>
          </label>
          {saveToResourceLibrary && <label style={{ display: 'block', margin: '12px 0 0 27px' }}>可見範圍<select value={resourceVisibilityScope} onChange={(event) => setResourceVisibilityScope(event.target.value)} style={{ display: 'block', marginTop: 5 }}><option value="private">私人（只有我和管理者）</option><option value="project">此專案成員</option><option value="organization">組織內所有登入使用者</option></select></label>}
        </div>}
        {resourceSaveError && <div role="alert" style={{ marginBottom: 12, color: 'var(--danger)' }}>{resourceSaveError} <button onClick={async () => { try { await savePublishedResource(); } catch (error) { setResourceSaveError(`保存失敗：${error.message}`); } }}>重試保存</button></div>}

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
                    ? 'var(--subtle)'
                    : 'var(--accent)',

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
                background: 'var(--danger-soft)',
                color: 'var(--danger)',
                padding: 12,
                borderRadius: 8,
                marginBottom: 14,
            }}
            >
            {buildError}
            </div>
        )}
        {validation && (
          <div style={{ marginBottom: 16, padding: 12, borderRadius: 8, background: validation.valid ? 'var(--surface-subtle)' : 'var(--danger-soft)', color: validation.valid ? 'var(--success)' : 'var(--danger)', fontSize: 13 }}>
            <strong>{validation.valid ? '✓ Mapping 驗證通過' : 'Mapping 驗證失敗'}</strong>
            {validation.errors?.map((item) => <div key={item}>• {item}</div>)}
            {validation.warnings?.map((item) => <div key={item} style={{ color: 'var(--warning)' }}>⚠ {item}</div>)}
          </div>
        )}
        {preview && <div style={{ marginBottom: 16, padding: 12, border: '1px solid var(--border)', borderRadius: 8, fontSize: 13 }}><strong>投影預覽</strong>{preview.entities.map((item) => { const duplicates = item.duplicate_primary_keys; const hasQualityIssues = item.missing_primary_key_samples.length > 0 || item.relations.some((relation) => relation.unmatched_samples.length) || duplicates?.duplicate_key_count; return <div key={item.entity} style={{ marginTop: 8 }}><b>{item.entity}</b>：可投影 {item.nodes} 節點，跳過 {item.skipped_missing_primary_key}；{duplicates?.duplicate_key_count > 0 && <span style={{ color: 'var(--warning)' }}> ⚠ 重複主鍵 {duplicates.duplicate_key_count} 組（多出 {duplicates.duplicate_row_count} 筆）</span>}{item.relations.map((relation) => <span key={relation.name}> {relation.name} {relation.matched}/{relation.candidates}（未匹配 {relation.unmatched}）</span>)}{hasQualityIssues && <details><summary>查看資料品質問題樣本</summary><pre style={{ whiteSpace: 'pre-wrap' }}>{JSON.stringify({ missing_primary_key: item.missing_primary_key_samples, duplicate_primary_keys: duplicates?.samples || [], unmatched_relations: item.relations.filter((relation) => relation.unmatched_samples.length).map((relation) => ({ relation: relation.name, rows: relation.unmatched_samples })) }, null, 2)}</pre></details>}</div>; })}</div>}

        {job && (
            <>
            <div
                style={{
                marginBottom: 12,
                padding: 12,
                borderRadius: 8,
                background:
                    job.status === 'done'
                    ? 'var(--success-soft)'
                    : job.status === 'failed'
                    ? 'var(--danger-soft)'
                    : 'var(--accent-soft)',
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
                <div style={{ marginTop: 14, padding: 14, border: '1px solid var(--border-strong)', borderRadius: 8, fontSize: 13 }}>
                    <strong>發布報告（{job.result.mode === 'projection' ? '唯讀圖譜投影' : job.result.mode}）</strong>
                    {job.result.data_quality_note && <div className="muted" style={{ marginTop: 6 }}>{job.result.data_quality_note}</div>}
                    {job.result.entities?.map((item) => <div key={item.entity} style={{ marginTop: 7 }}>{item.entity}：新增 {item.created}，更新 {item.updated}，未變更 {item.unchanged}，跳過 {item.skipped_missing_primary_key}{item.deletion_candidates ? `，清理候選 ${item.deletion_candidates}` : ''}</div>)}
                    {job.result.relations?.map((item, index) => <div key={`${item.entity}-${item.relation}-${index}`} style={{ marginTop: 4, color: 'var(--muted)' }}>{item.entity}.{item.relation}：處理 {item.processed} 筆</div>)}
                    {job.result.data_quality?.filter((item) => item.duplicate_primary_keys?.duplicate_key_count).map((item) => <div key={item.entity} style={{ marginTop: 4, color: 'var(--warning)' }}>⚠ {item.entity}：重複主鍵 {item.duplicate_primary_keys.duplicate_key_count} 組（多出 {item.duplicate_primary_keys.duplicate_row_count} 筆）</div>)}
                </div>
            )}

            {job.status === 'done' && (
                <div
                style={{
                    marginTop: 14,
                    padding: 14,
                    background: 'var(--surface-subtle)',
                    borderRadius: 8,
                    color: 'var(--success)',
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
                    background: 'var(--danger-soft)',
                    borderRadius: 8,
                    color: 'var(--danger)',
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
