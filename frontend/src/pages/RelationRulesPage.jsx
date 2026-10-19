import { useCallback, useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { apiUrl } from '../config';

const inputStyle = { display: 'block', boxSizing: 'border-box', width: '100%', marginTop: 6, padding: '9px 10px', border: '1px solid #d0d5dd', borderRadius: 7, background: '#fff' };
const primaryButton = { border: 0, borderRadius: 7, padding: '9px 14px', background: '#185fa5', color: '#fff', cursor: 'pointer' };

function columnsFor(mapping) {
  if (!mapping) return [];
  const mapped = Object.values(mapping.properties || {}).map((property) => property?.column).filter(Boolean);
  const primaryKey = mapping.ingestion?.primary_key || 'id';
  return [...new Set([primaryKey, ...mapped])];
}

function propertyNamesFor(mapping) {
  return mapping ? Object.keys(mapping.properties || {}) : [];
}

export default function RelationRulesPage() {
  const { projectId } = useParams();
  const [mappings, setMappings] = useState([]);
  const [rules, setRules] = useState([]);
  const [form, setForm] = useState({ source_entity: '', relation_name: 'related_to', target_entity: '', source_column: '', target_column: '', display_property: '' });
  const [preview, setPreview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback(async () => {
    setError('');
    try {
      const [mappingResponse, ruleResponse] = await Promise.all([
        fetch(apiUrl(`/builder/mappings?project_id=${encodeURIComponent(projectId)}`)),
        fetch(apiUrl(`/builder/relation-rules?project_id=${encodeURIComponent(projectId)}`)),
      ]);
      const [mappingBody, ruleBody] = await Promise.all([mappingResponse.json(), ruleResponse.json()]);
      if (!mappingResponse.ok) throw new Error(mappingBody.detail || '無法載入專案 Mapping');
      if (!ruleResponse.ok) throw new Error(ruleBody.detail || '無法載入 Relation Rules');
      const nextMappings = mappingBody.mappings || [];
      setMappings(nextMappings);
      setRules(ruleBody.relation_rules || []);
      setForm((current) => {
        if (current.source_entity || current.target_entity) return current;
        const source = nextMappings.find((mapping) => mapping.entity === 'MaintenanceTickets') || nextMappings[0];
        const target = nextMappings.find((mapping) => mapping.entity === 'Assets') || nextMappings.find((mapping) => mapping.entity !== source?.entity);
        const sourceColumns = columnsFor(source);
        const targetColumns = columnsFor(target);
        return {
          ...current,
          source_entity: source?.entity || '',
          target_entity: target?.entity || '',
          source_column: sourceColumns.includes('asset_code') ? 'asset_code' : sourceColumns[0] || '',
          target_column: targetColumns.includes('asset_code') ? 'asset_code' : targetColumns[0] || '',
          display_property: propertyNamesFor(target).includes('name') ? 'name' : propertyNamesFor(target)[0] || '',
        };
      });
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '載入失敗');
    } finally { setLoading(false); }
  }, [projectId]);

  useEffect(() => { load(); }, [load]);

  const sourceMapping = useMemo(() => mappings.find((mapping) => mapping.entity === form.source_entity), [mappings, form.source_entity]);
  const targetMapping = useMemo(() => mappings.find((mapping) => mapping.entity === form.target_entity), [mappings, form.target_entity]);
  const updateEntity = (key, value) => {
    setPreview(null);
    setForm((current) => ({ ...current, [key]: value, ...(key === 'source_entity' ? { source_column: '' } : { target_column: '', display_property: '' }) }));
  };

  const previewRule = async () => {
    setError(''); setPreview(null); setWorking(true);
    try {
      const response = await fetch(apiUrl('/builder/relation-rules/preview'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, ...form }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || 'Relation Rule 品質檢查失敗');
      setPreview(body);
      return body;
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '預覽失敗');
      return null;
    } finally { setWorking(false); }
  };

  const saveRule = async (event) => {
    event.preventDefault();
    setError('');
    const checked = preview || await previewRule();
    if (!checked) return;
    if (!checked.publishable) { setError(checked.blocking_errors?.join('；') || '目標關聯鍵不唯一，不能安全發布。'); return; }
    setWorking(true);
    try {
      const response = await fetch(apiUrl('/builder/relation-rules'), {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ project_id: projectId, ...form }),
      });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || 'Relation Rule 發布失敗');
      setRules((current) => [...current.filter((rule) => !(rule.source_entity === body.source_entity && rule.relation_name === body.relation_name)), body]);
      setPreview(null);
    } catch (requestError) {
      setError(requestError instanceof Error ? requestError.message : '發布失敗');
    } finally { setWorking(false); }
  };

  const removeRule = async (rule) => {
    if (!window.confirm(`刪除 Relation Rule「${rule.source_entity}.${rule.relation_name} → ${rule.target_entity}」？`)) return;
    setError('');
    try {
      const response = await fetch(apiUrl(`/builder/relation-rules/${encodeURIComponent(rule.id)}?project_id=${encodeURIComponent(projectId)}`), { method: 'DELETE' });
      const body = await response.json();
      if (!response.ok) throw new Error(body.detail || '刪除失敗');
      setRules((current) => current.filter((item) => item.id !== rule.id));
    } catch (requestError) { setError(requestError instanceof Error ? requestError.message : '刪除失敗'); }
  };

  return <div style={{ width: '100%', boxSizing: 'border-box', overflowY: 'auto', padding: '30px 36px' }}>
    <h2 style={{ marginTop: 0 }}>Relation Rules</h2>
    <p style={{ maxWidth: 820, color: '#667085', lineHeight: 1.6 }}>在這裡建立跨 Entity 的資料關聯規則。Source 是持有外鍵的一方；AI 可先查 Target，再將 Target 欄位值 handoff 到 Source 查詢。</p>
    {error && <p role="alert" style={{ marginTop: 14, padding: '10px 12px', color: '#b42318', background: '#fef3f2', borderRadius: 7 }}>{error}</p>}
    <section style={{ maxWidth: 920, marginTop: 22, padding: 20, border: '1px solid #d0d5dd', borderRadius: 10, background: '#fff' }}>
      <h3 style={{ marginTop: 0 }}>新增或更新關聯規則</h3>
      {loading ? <p>載入 Mapping 中…</p> : mappings.length < 2 ? <p style={{ color: '#667085' }}>至少要有兩個已儲存的 Entity Mapping。請先到「資料模型」完成並儲存 Mapping。</p> : <form onSubmit={saveRule}>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fit, minmax(210px, 1fr))', gap: 14 }}>
          <label>Source Entity（外鍵所在）<select required value={form.source_entity} onChange={(event) => updateEntity('source_entity', event.target.value)} style={inputStyle}><option value="">選擇 Entity</option>{mappings.map((mapping) => <option key={mapping.entity} value={mapping.entity}>{mapping.label || mapping.entity} ({mapping.entity})</option>)}</select></label>
          <label>Source column<select required disabled={!sourceMapping} value={form.source_column} onChange={(event) => { setPreview(null); setForm((current) => ({ ...current, source_column: event.target.value })); }} style={inputStyle}><option value="">選擇欄位</option>{columnsFor(sourceMapping).map((column) => <option key={column} value={column}>{column}</option>)}</select></label>
          <label>Target Entity（被參照資料）<select required value={form.target_entity} onChange={(event) => updateEntity('target_entity', event.target.value)} style={inputStyle}><option value="">選擇 Entity</option>{mappings.filter((mapping) => mapping.entity !== form.source_entity).map((mapping) => <option key={mapping.entity} value={mapping.entity}>{mapping.label || mapping.entity} ({mapping.entity})</option>)}</select></label>
          <label>Target column<select required disabled={!targetMapping} value={form.target_column} onChange={(event) => { setPreview(null); setForm((current) => ({ ...current, target_column: event.target.value })); }} style={inputStyle}><option value="">選擇欄位</option>{columnsFor(targetMapping).map((column) => <option key={column} value={column}>{column}</option>)}</select></label>
          <label>Relation name<input required value={form.relation_name} onChange={(event) => { setPreview(null); setForm((current) => ({ ...current, relation_name: event.target.value })); }} style={inputStyle} /></label>
          <label>顯示屬性<select value={form.display_property} onChange={(event) => setForm((current) => ({ ...current, display_property: event.target.value }))} style={inputStyle}><option value="">不指定</option>{propertyNamesFor(targetMapping).map((property) => <option key={property} value={property}>{property}</option>)}</select></label>
        </div>
        <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginTop: 16 }}>
          <button type="button" disabled={working} onClick={previewRule} style={{ ...primaryButton, background: '#fff', color: '#185fa5', border: '1px solid #185fa5' }}>{working ? '檢查中…' : '檢查關聯品質'}</button>
          <button type="submit" disabled={working || (preview && !preview.publishable)} style={{ ...primaryButton, opacity: working || (preview && !preview.publishable) ? 0.6 : 1 }}>{working ? '處理中…' : '發布 Relation Rule'}</button>
        </div>
        {preview && <div style={{ marginTop: 14, padding: 12, borderRadius: 8, background: preview.publishable ? '#ecfdf3' : '#fef3f2', color: preview.publishable ? '#067647' : '#b42318', fontSize: 13 }}>
          命中來源列：{preview.matched_source_row_count}/{preview.source_non_empty_row_count}；目標鍵唯一：{preview.target_key_unique ? '是' : '否'}；{preview.match_rate == null ? '沒有非空來源鍵' : `命中率 ${Math.round(preview.match_rate * 100)}%`}
          {preview.blocking_errors?.map((message) => <div key={message} style={{ marginTop: 4 }}>{message}</div>)}
        </div>}
        <p style={{ marginTop: 12, color: '#667085', fontSize: 13, lineHeight: 1.55 }}>ESP32-CAM 範例應設定：Source <code>MaintenanceTickets</code> / <code>asset_code</code>，Target <code>Assets</code> / <code>asset_code</code>，Relation name <code>related_to</code>，顯示屬性 <code>name</code>。</p>
      </form>}
    </section>
    <section style={{ maxWidth: 920, marginTop: 22, padding: 20, border: '1px solid #d0d5dd', borderRadius: 10, background: '#fff' }}>
      <h3 style={{ marginTop: 0 }}>已發布規則（{rules.length}）</h3>
      {loading ? <p>載入中…</p> : rules.length === 0 ? <p style={{ color: '#667085' }}>目前沒有 Relation Rule；新增並發布後，自適應查詢才能跨 Entity handoff。</p> : rules.map((rule) => <div key={rule.id} style={{ display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 12, justifyContent: 'space-between', padding: '12px 0', borderTop: '1px solid #eaecf0' }}><div><strong>{rule.source_entity}.{rule.source_column}</strong> → <strong>{rule.target_entity}.{rule.target_column}</strong><div style={{ color: '#667085', fontSize: 13 }}>rule_id: {rule.id} · {rule.relation_name}{rule.display_property ? ` · 顯示 ${rule.display_property}` : ''}</div></div><button onClick={() => removeRule(rule)} style={{ border: '1px solid #fda29b', borderRadius: 6, padding: '6px 10px', color: '#b42318', background: '#fff', cursor: 'pointer' }}>刪除</button></div>)}
    </section>
  </div>;
}
