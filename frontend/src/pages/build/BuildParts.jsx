import { useId, useState } from 'react';
import { mappingKey } from './buildModel';

// Presentational pieces of the add / connect data wizard.
export function Card({ title, children }) {
  return (
    <div
      style={{
        background: 'var(--surface)',
        border: '1px solid var(--border)',
        borderRadius: 'var(--radius-lg)',
        padding: 20,
        marginBottom: 18,
        boxShadow: 'var(--shadow-sm)',
      }}
    >
      <h3 style={{ margin: '0 0 16px', fontSize: 16 }}>{title}</h3>
      {children}
    </div>
  );
}

export function HelpTip({ children }) {
  const [open, setOpen] = useState(false);
  return (
    <span className="help-tip" onMouseEnter={() => setOpen(true)} onMouseLeave={() => setOpen(false)}>
      <button type="button" className="help-tip-trigger" aria-label="說明" aria-expanded={open} onFocus={() => setOpen(true)} onBlur={() => setOpen(false)} onClick={(event) => { event.preventDefault(); setOpen((value) => !value); }}>?</button>
      {open && <span role="tooltip" className="help-tip-bubble">{children}</span>}
    </span>
  );
}

export function Input({ label, help, value, onChange, disabled = false, containerStyle, type = 'text' }) {
  const id = useId();
  return (
    <div style={{ display: 'block', marginBottom: 14, ...containerStyle }}>
      <div style={{ fontSize: 13, color: 'var(--text)', fontWeight: 600, marginBottom: 6 }}>
        <label htmlFor={id} style={{ display: "inline", margin: 0 }}>{label}</label>{help && <HelpTip>{help}</HelpTip>}
      </div>

      <input
        id={id}
        type={type}
        value={value}
        disabled={disabled}
        onChange={(e) => onChange?.(e.target.value)}
        style={{
          width: '100%',
          boxSizing: 'border-box',
          background: disabled ? 'var(--surface-sunken)' : 'var(--surface)',
        }}
      />
    </div>
  );
}

export function BuildStatusOverview({ buildSources, schema, schemaError, schemaLoading, sourceId, sourceType, sourcePath, googleSheetsConfig, postgresConfig, httpJsonConfig, knowledgeName, sources, selectedTables, entities, validation }) {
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

  const metricStyle = { minWidth: 120, padding: '8px 12px', borderRadius: 8, background: 'var(--surface-subtle, var(--surface-subtle))' };
  const statusStyle = (tone) => ({
    display: 'inline-flex',
    alignItems: 'center',
    borderRadius: 6,
    padding: '2px 8px',
    color: tone === 'danger' ? 'var(--danger, var(--danger))' : tone === 'success' ? 'var(--success, #16734a)' : 'var(--muted, #617389)',
    background: tone === 'danger' ? 'var(--surface-subtle)' : tone === 'success' ? 'var(--success-soft)' : 'var(--surface-subtle)',
    fontSize: 12,
    fontWeight: 600,
  });

  return (
    <section aria-label="本次資料來源與表格狀態" aria-live="polite" style={{ marginBottom: 18, padding: 14, border: '1px solid var(--border, var(--border))', borderRadius: 12, background: 'var(--surface, var(--surface))' }}>
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'baseline', gap: 12, flexWrap: 'wrap', marginBottom: 10 }}>
        <strong>本次資料狀態</strong>
        {failedCount > 0 && <span style={{ color: 'var(--danger, var(--danger))', fontSize: 13 }}>{failedCount} 個來源需要處理</span>}
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(120px, 1fr))', gap: 8 }}>
        <div style={metricStyle}><div style={{ color: 'var(--muted, var(--muted))', fontSize: 12 }}>來源狀態</div><strong>{connectedCount}/{overviewSources.length} 可用</strong>{loadingCount > 0 && <small style={{ display: 'block', color: 'var(--muted, var(--muted))' }}>{loadingCount} 個讀取中</small>}{pendingCount > 0 && <small style={{ display: 'block', color: 'var(--muted, var(--muted))' }}>{pendingCount} 個待檢查</small>}</div>
        <div style={metricStyle}><div style={{ color: 'var(--muted, var(--muted))', fontSize: 12 }}>已選取資料表</div><strong>{selectedCount}/{tables.length}</strong></div>
        <div style={metricStyle}><div style={{ color: 'var(--muted, var(--muted))', fontSize: 12 }}>對應設定草稿</div><strong>{mappedCount}/{selectedCount}</strong></div>
        <div style={metricStyle}><div style={{ color: 'var(--muted, var(--muted))', fontSize: 12 }}>模型驗證</div><strong style={{ color: validation ? (validation.valid ? 'var(--success, #16734a)' : 'var(--danger, var(--danger))') : 'inherit' }}>{validation ? (validation.valid ? '通過' : `需修正 · ${validation.errors?.length || 0} 項`) : '尚未檢查'}</strong></div>
      </div>
      <details style={{ marginTop: 10 }}>
        <summary style={{ cursor: 'pointer', color: 'var(--accent, var(--accent-strong))', fontSize: 13, fontWeight: 600 }}>查看來源與資料表明細</summary>
        <div style={{ maxHeight: 300, overflowY: 'auto', marginTop: 10, display: 'grid', gap: 10 }}>
          {overviewSources.map((source) => {
            const sourceTables = tables.filter((table) => table.sourceId === source.id);
            const failed = source.status === 'error';
            return (
              <section key={source.id} style={{ padding: 12, borderRadius: 8, background: 'var(--surface-subtle, var(--surface-subtle))' }}>
                <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                  <div><strong>{source.name}</strong><span style={{ marginLeft: 8, color: 'var(--muted, var(--muted))', fontSize: 12 }}>{sourceTypeLabel(source.type)}</span></div>
                  <span style={statusStyle(failed ? 'danger' : source.status === 'ready' ? 'success' : 'muted')}>{failed ? '讀取失敗' : source.status === 'ready' ? `${source.type === 'uploaded_file' ? '檔案已讀取' : '來源可讀取'} · ${sourceTables.length} 張表` : source.status === 'loading' ? '讀取中…' : '待檢查'}</span>
                </div>
                {failed && <div role="alert" style={{ marginTop: 6, color: 'var(--danger, var(--danger))', fontSize: 13 }}>{source.error || '請回到來源設定重新驗證。'}</div>}
                {sourceTables.length > 0 && <div style={{ display: 'grid', gap: 5, marginTop: 8 }}>
                  {sourceTables.map((table) => {
                    const key = mappingKey({ sourceId: table.sourceId, sourceTable: table.name });
                    const selected = selectedTables.includes(key);
                    const hasMapping = entityKeys.has(key);
                    const mappedEntity = entities.find((entity) => mappingKey(entity) === key);
                    const wasValidated = mappedEntity && validation?.checked_entities?.includes(mappedEntity.entity);
                    const validationFailed = wasValidated && !validation.valid;
                    const status = !selected ? '未納入' : validationFailed ? '驗證未通過' : wasValidated ? '驗證通過' : hasMapping ? '對應設定草稿已建立' : '待設定對應設定';
                    return <div key={key} style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, padding: '5px 0', borderTop: '1px solid var(--border, var(--border))', fontSize: 13 }}>
                      <span>{table.name}<span style={{ marginLeft: 8, color: 'var(--muted, var(--muted))', fontSize: 12 }}>{Number.isFinite(table.row_count) ? `${table.row_count} 筆` : ''}</span></span>
                      <span style={statusStyle(validationFailed ? 'danger' : wasValidated ? 'success' : 'muted')}>{status}</span>
                    </div>;
                  })}
                </div>}
                {!failed && sourceTables.length === 0 && <div style={{ marginTop: 6, color: 'var(--muted, var(--muted))', fontSize: 13 }}>{source.status === 'ready' ? '本次沒有選取資料表。' : '資料表清單尚未載入。'}</div>}
              </section>
            );
          })}
        </div>
      </details>
    </section>
  );
}
