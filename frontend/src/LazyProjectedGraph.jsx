import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Background, Controls, MiniMap, ReactFlow, useEdgesState, useNodesState } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { Link } from 'react-router-dom';
import { Badge, Empty, Loading, Notice } from './ui';
import { request, useUnsavedChanges } from './api';
import GraphSourceLegend from './GraphSourceLegend';
import { confirmDialog, toast } from './feedback';

const stateKey = (projectId) => `sogavkg:graph-view:${projectId}`;
// Data-type colors: the brand teal first, then hues that stay distinguishable on white.
const palette = ['#087e8b', '#3b6fd8', '#8056b3', '#b4691b', '#13734d', '#b8456f', '#5f6f2a', '#2f8fb0'];
function paletteColor(key) {
  let hash = 0;
  for (const character of String(key || '')) hash = (hash * 31 + character.codePointAt(0)) >>> 0;
  return palette[hash % palette.length];
}
const escapeXml = (value) => String(value ?? '').replace(/[&<>"']/g, (character) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&apos;' })[character]);
function graphNodeColor(node, metadata) {
  const color = metadata[node.data.entity]?.color;
  if (color) return color;
  return String(node.style?.border || '').match(/#[0-9a-f]{3,8}\b/i)?.[0] || palette[0];
}
function createGraphExportSvg(nodes, edges, metadata) {
  const nodeSizes = nodes.map((node) => ({
    node,
    width: node.measured?.width || node.width || Number.parseFloat(node.style?.width) || 210,
    height: node.measured?.height || node.height || Number.parseFloat(node.style?.height) || 88,
  }));
  const padding = 48;
  const headerHeight = 78;
  const minX = Math.min(...nodeSizes.map(({ node }) => node.position.x));
  const minY = Math.min(...nodeSizes.map(({ node }) => node.position.y));
  const maxX = Math.max(...nodeSizes.map(({ node, width }) => node.position.x + width));
  const maxY = Math.max(...nodeSizes.map(({ node, height }) => node.position.y + height));
  const graphWidth = Math.max(1, maxX - minX);
  const graphHeight = Math.max(1, maxY - minY);
  const width = Math.ceil(graphWidth + padding * 2);
  const sourceNames = [...new Map(Object.entries(metadata).map(([entity, item]) => [item.label || entity, { name: item.label || entity, color: item.color }])).values()];
  const legendColumns = Math.max(1, Math.floor((width - padding * 2) / 240));
  const legendRows = Math.ceil(sourceNames.length / legendColumns);
  const footerHeight = Math.max(62, legendRows * 22 + 24);
  const height = Math.ceil(graphHeight + padding * 2 + headerHeight + footerHeight);
  const xOf = (node) => node.position.x - minX + padding;
  const yOf = (node) => node.position.y - minY + padding + headerHeight;
  const sizes = new Map(nodeSizes.map(({ node, width: nodeWidth, height: nodeHeight }) => [node.id, { width: nodeWidth, height: nodeHeight }]));
  const nodeById = new Map(nodes.map((node) => [node.id, node]));
  const sourceLegend = sourceNames.map((source, index) => {
    const x = padding + (index % legendColumns) * 240;
    const y = height - footerHeight + 24 + Math.floor(index / legendColumns) * 22;
    return `<circle cx="${x}" cy="${y - 4}" r="6" fill="${escapeXml(source.color)}"/><text x="${x + 14}" y="${y}" class="legend" textLength="210" lengthAdjust="spacingAndGlyphs">${escapeXml(source.name || '來源未標示')}</text>`;
  }).join('');
  const edgeSvg = edges.map((edge) => {
    const source = nodeById.get(edge.source), target = nodeById.get(edge.target);
    if (!source || !target) return '';
    const fromSize = sizes.get(source.id), toSize = sizes.get(target.id);
    const x1 = xOf(source) + fromSize.width, y1 = yOf(source) + fromSize.height / 2;
    const x2 = xOf(target), y2 = yOf(target) + toSize.height / 2;
    const bend = Math.max(42, Math.abs(x2 - x1) * 0.45);
    const label = edge.label ? `<text x="${(x1 + x2) / 2}" y="${(y1 + y2) / 2 - 8}" text-anchor="middle" class="edge-label">${escapeXml(edge.label)}</text>` : '';
    const stroke = edge.style?.stroke || '#94a3b8';
    const dash = edge.style?.strokeDasharray ? ' stroke-dasharray="5 4"' : '';
    return `<path d="M ${x1} ${y1} C ${x1 + bend} ${y1}, ${x2 - bend} ${y2}, ${x2} ${y2}" fill="none" stroke="${escapeXml(stroke)}" stroke-width="2"${dash} marker-end="url(#arrow)"/>${label}`;
  }).join('');
  const nodesSvg = nodeSizes.map(({ node, width: nodeWidth, height: nodeHeight }) => {
    const x = xOf(node), y = yOf(node), color = graphNodeColor(node, metadata);
    const title = String(node.data.displayName || node.data.entity || '未命名節點');
    const titleLines = title.match(/.{1,14}/gu) || [title];
    const titleSvg = titleLines.slice(0, 3).map((line, index) => `<text x="${x + 18}" y="${y + 31 + index * 21}" class="title">${escapeXml(line)}</text>`).join('');
    const subY = y + Math.min(nodeHeight - 13, 38 + Math.min(titleLines.length, 3) * 18);
    const subtitle = node.data.kind === 'vocabulary'
      ? `專案詞彙表 · ${node.data.term_count || 0} 個詞`
      : `${node.data.kind === 'entity' ? '資料類型' : node.data.entity || ''} · ${node.data.sourceName || '來源未標示'}`;
    const borderRadius = node.data.kind === 'entity' ? 12 : 10;
    return `<g><rect x="${x}" y="${y}" width="${nodeWidth}" height="${nodeHeight}" rx="${borderRadius}" fill="#ffffff" stroke="${escapeXml(color)}" stroke-width="2"/><rect x="${x}" y="${y}" width="6" height="${nodeHeight}" rx="3" fill="${escapeXml(color)}"/>${titleSvg}<text x="${x + 18}" y="${subY}" class="subtitle" textLength="${Math.max(30, nodeWidth - 32)}" lengthAdjust="spacingAndGlyphs">${escapeXml(subtitle)}</text></g>`;
  }).join('');
  return `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}" viewBox="0 0 ${width} ${height}"><defs><marker id="arrow" markerWidth="9" markerHeight="7" refX="8" refY="3.5" orient="auto"><path d="M0,0 L9,3.5 L0,7 z" fill="#94a3b8"/></marker><style>text{font-family:Arial,"Noto Sans TC",sans-serif}.heading{font-size:21px;font-weight:700;fill:#172b4d}.meta{font-size:12px;fill:#64748b}.title{font-size:14px;font-weight:700;fill:#1e293b}.subtitle{font-size:10px;fill:#64748b}.edge-label{font-size:10px;fill:#475569;paint-order:stroke;stroke:#fff;stroke-width:5px;stroke-linejoin:round}.legend{font-size:11px;fill:#475569}</style></defs><rect width="100%" height="100%" fill="#f7fafb"/><text x="${padding}" y="36" class="heading">知識圖譜</text><text x="${padding}" y="58" class="meta">${nodes.length} 個節點 · ${edges.length} 條連線 · 僅包含目前已載入資料</text><g>${edgeSvg}</g><g>${nodesSvg}</g>${sourceLegend}</svg>`;
}
function displayNode(node) {
  const subtitle = node.data.kind === 'group'
    ? `${node.data.group.kind === 'folder' ? '資料夾 · ' : node.data.group.kind === 'drive' ? 'Drive · ' : node.data.group.kind === 'sheets' ? 'Sheets · ' : ''}${node.data.memberCount} 個概念`
    : `${node.data.kind === 'entity' ? '資料類型' : node.data.entity} · ${node.data.sourceName || '來源未標示'}`;
  return { ...node, sourcePosition: 'right', targetPosition: 'left', data: { ...node.data, label: <div className={`graph-node-label kind-${node.data.kind}`}><strong>{node.data.displayName || node.data.entity}</strong><div className="graph-node-subtitle">{subtitle}</div>{node.data.kind === 'entity' && <button type="button" className="graph-node-info nodrag" data-node-details="true" title="查看欄位與對應設定" aria-label={`查看 ${node.data.displayName || node.data.entity} 的欄位與對應設定`}>i</button>}</div> } };
}
function writeSnapshot(projectId, snapshot) {
  if (!snapshot) return;
  try {
    sessionStorage.setItem(stateKey(projectId), JSON.stringify(snapshot));
  } catch { /* The graph remains usable when storage is unavailable. */ }
}
const folderStyle = { width: 210, border: '1.5px dashed var(--accent)', borderLeft: '6px solid var(--accent)', borderRadius: 12, background: 'var(--surface)', boxShadow: '0 2px 8px rgba(23, 44, 59, .08)' };
function groupNode(group, index, position) {
  return displayNode({
    id: `group:${group.id}`, position: position || { x: 70 + index % 4 * 245, y: 70 + Math.floor(index / 4) * 125 },
    className: group.kind === 'folder' ? 'graph-folder-node' : undefined,
    data: { kind: 'group', group, displayName: group.label, memberCount: group.member_count },
    style: group.kind === 'folder' ? folderStyle : { width: 210, border: '1.5px solid var(--accent)', borderLeft: '6px solid var(--accent)', borderRadius: 12, background: 'var(--accent-soft)', boxShadow: '0 2px 8px rgba(23, 44, 59, .08)' },
  });
}
// Change a group's member count and label in place, keeping its position.
function updateGroupNode(node, group) {
  return displayNode({ ...node, data: { ...node.data, group: { ...node.data.group, ...group }, displayName: group.label ?? node.data.displayName, memberCount: group.member_count ?? node.data.memberCount } });
}

function conceptNodes(page, position, offset) {
  return page.nodes.map((entity, index) => {
    const color = paletteColor(entity.id);
    return displayNode({
      id: `entity:${entity.id}`,
      position: { x: position.x + ((offset + index) % 4) * 245, y: position.y + Math.floor((offset + index) / 4) * 125 },
      data: { kind: 'entity', entity: entity.id, displayName: entity.label, groupId: page.group.id,
        sourceName: entity.source_name, color, relations: page.edges.filter((edge) => edge.source === entity.id) },
      style: { width: 210, border: `1.5px solid ${color}`, borderLeft: `6px solid ${color}`, borderRadius: 12, background: 'var(--surface)', boxShadow: '0 2px 8px rgba(23, 44, 59, .08)' },
    });
  });
}
function InstancePanel({ node, projectId, onClose, onSave }) {
  const [draft, setDraft] = useState({});
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const closeButton = useRef(null);
  const panel = useRef(null);
  const editable = new Set(node.data.editable_fields || []);
  const changed = Object.entries(draft).filter(([key, value]) => String(node.data.properties?.[key] ?? '') !== value);
  useUnsavedChanges(changed.length > 0);
  const close = useCallback(async () => {
    if (busy) return;
    if (!changed.length || await confirmDialog({ title: '捨棄尚未儲存的欄位變更？', message: '關閉後，這次修改的欄位值會遺失。', confirmLabel: '捨棄並關閉', danger: true })) onClose();
  }, [busy, changed.length, onClose]);
  useEffect(() => { closeButton.current?.focus(); }, []);
  useEffect(() => {
    const handle = (event) => {
      if (event.key === 'Escape') close();
      if (event.key === 'Tab') {
        const elements = [...panel.current.querySelectorAll('button:not(:disabled), textarea, select, input, summary')];
        const first = elements[0], last = elements[elements.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
      }
    };
    document.addEventListener('keydown', handle);
    return () => document.removeEventListener('keydown', handle);
  }, [close]);
  async function save() {
    if (busy || !changed.length) return;
    setBusy(true); setError('');
    try {
      const changes = Object.fromEntries(changed.map(([key, value]) => {
        const original = node.data.properties[key];
        if (typeof original === 'number') {
          if (!value.trim() || !Number.isFinite(Number(value))) throw new Error(`${key} 請輸入有效數字。`);
          return [key, Number(value)];
        }
        if (typeof original === 'boolean') return [key, value === 'true'];
        return [key, value];
      }));
      const result = await request(`/query/graph/projection/records/${encodeURIComponent(node.data.entity)}?project_id=${projectId}`, { method: 'PATCH', body: JSON.stringify({ source_id: node.data.source_id, changes, expected: Object.fromEntries(changed.map(([key]) => [key, node.data.properties[key] ?? null])) }) });
      onSave(node.id, result.data, result.label); setDraft({}); setEditing(false);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <><button type="button" className="graph-detail-backdrop" aria-label="關閉資料詳細資訊" onClick={close} /><aside ref={panel} className="graph-detail-panel graph-detail-panel--instance" role="dialog" aria-modal="true" aria-label="資料詳細資訊">
    <div className="row-between"><Badge>{node.data.entity}</Badge><button ref={closeButton} disabled={busy} onClick={close}>關閉</button></div>
    <h2 style={{ marginTop: 20 }}>{node.data.displayName}</h2><p className="muted">來源：{node.data.sourceName || '自動解析來源'}</p>
    {!editable.size && <p className="muted">此來源或資料類型目前沒有可編輯的欄位。</p>}
    {editing && <Notice>儲存會寫回原始資料來源。識別欄位與關聯鍵保持唯讀。</Notice>}
    {Object.entries(node.data.properties || {}).map(([key, value]) => <div key={key} style={{ padding: '12px 0', borderBottom: '1px solid var(--border)' }}>
      <label><span className="muted">{key} {!editable.has(key) && <small>· 唯讀</small>}</span>
        {editing && editable.has(key) ? typeof value === 'boolean' ? <select style={{ display: 'block', width: '100%' }} value={draft[key] ?? String(value)} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })}><option value="true">true</option><option value="false">false</option></select>
          : <textarea rows={2} style={{ display: 'block', width: '100%', marginTop: 6 }} value={draft[key] ?? String(value ?? '')} onChange={(event) => setDraft({ ...draft, [key]: event.target.value })} />
          : <div style={{ overflowWrap: 'anywhere' }}>{value == null ? '—' : typeof value === 'object' ? JSON.stringify(value) : String(value)}</div>}
      </label>
    </div>)}
    {changed.length > 0 && <details style={{ marginTop: 16 }}><summary>檢視 {changed.length} 個欄位變更</summary>{changed.map(([field, value]) => <p key={field}><strong>{field}</strong><br />{String(node.data.properties[field] ?? '空值')} → {value || '空字串'}</p>)}</details>}
    <Notice error={error} />
    <div className="actions" style={{ marginTop: 18 }}>{editing ? <><button className="primary" disabled={busy || !changed.length} onClick={save}>{busy ? '儲存中…' : '儲存變更'}</button><button disabled={busy} onClick={() => { setEditing(false); setDraft({}); setError(''); }}>取消編輯</button></> : editable.size > 0 && <button className="primary" onClick={() => setEditing(true)}>編輯資料</button>}</div>
  </aside></>;
}

function ConceptMappingPanel({ concept, projectId, canEdit, paging, onLoadMore, onClose }) {
  const [details, setDetails] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [copied, setCopied] = useState(false);
  const closeButton = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ project_id: projectId });
    request(`/query/graph/concepts/${encodeURIComponent(concept.entity)}/mapping?${params}`, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) setDetails(result); })
      .catch((cause) => { if (!controller.signal.aborted) setError(cause.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [concept.entity, projectId]);
  useEffect(() => { closeButton.current?.focus(); }, []);
  useEffect(() => {
    const handleKey = (event) => { if (event.key === 'Escape') onClose(); };
    document.addEventListener('keydown', handleKey);
    return () => document.removeEventListener('keydown', handleKey);
  }, [onClose]);
  async function copyYaml() {
    if (!details?.yaml) return;
    try { await navigator.clipboard.writeText(details.yaml); setCopied(true); setTimeout(() => setCopied(false), 1600); }
    catch { setError('無法存取剪貼簿，請直接選取 YAML 複製。'); }
  }
  const mapping = details?.mapping || {};
  const ingestion = mapping.ingestion || {};
  const propertyCount = Object.keys(mapping.properties || {}).length;
  const relationCount = Object.keys(mapping.relations || {}).length;
  return <><button type="button" className="graph-detail-backdrop" aria-label="關閉概念節點資訊" onClick={onClose} /><aside className="graph-detail-panel graph-detail-panel--concept" role="dialog" aria-modal="true" aria-label="概念節點詳細資訊與對應設定 YAML">
    <div className="row-between"><Badge>概念節點</Badge><button ref={closeButton} onClick={onClose}>關閉</button></div>
    <h2 style={{ marginTop: 20 }}>{concept.label || concept.entity}</h2>
    <p className="muted">資料類型識別碼：<code>{concept.entity}</code></p>
    {loading ? <Loading text="正在讀取對應設定…" /> : error ? <Notice error={error} /> : <>
      <section className="card" style={{ margin: '18px 0' }}><h3>節點資訊</h3>
        <dl style={{ display: 'grid', gridTemplateColumns: 'minmax(110px, auto) 1fr', gap: '9px 14px', margin: 0 }}>
          <dt className="muted">建立時間</dt><dd style={{ margin: 0 }}>{details.created_at || '未記錄（此對應設定建立於時間記錄功能加入之前）'}</dd>
          <dt className="muted">來源</dt><dd style={{ margin: 0 }}>{concept.sourceName || '未標示來源'}</dd>
          <dt className="muted">來源資料表</dt><dd style={{ margin: 0 }}>{ingestion.source_table || mapping.source?.table || '—'}</dd>
          <dt className="muted">主鍵</dt><dd style={{ margin: 0 }}>{ingestion.primary_key || '—'}</dd>
          <dt className="muted">欄位／關係</dt><dd style={{ margin: 0 }}>{propertyCount} 個欄位 · {relationCount} 個關係</dd>
        </dl>
      </section>
      {details.read_settings && <section className="card" style={{ margin: '18px 0' }}><h3>API 讀取設定</h3>
        <dl style={{ display: 'grid', gridTemplateColumns: 'minmax(110px, auto) 1fr', gap: '9px 14px', margin: 0 }}>
          <dt className="muted">端點</dt><dd style={{ margin: 0 }}><code>{details.read_settings.endpoint}</code></dd>
          <dt className="muted">資料列位置</dt><dd style={{ margin: 0 }}>{details.read_settings.records_path || 'JSON 根陣列'}</dd>
          <dt className="muted">分頁方式</dt><dd style={{ margin: 0 }}>{details.read_settings.pagination_mode === 'none' ? 'API 目前只設定單次回應' : details.read_settings.pagination_mode === 'auto' ? '自動辨識（若無 API 分頁能力則為單次回應）' : '系統自動處理'}</dd>
          <dt className="muted">每批顯示</dt><dd style={{ margin: 0 }}>{paging?.batch_size || details.read_settings.batch_size} 筆</dd>
          <dt className="muted">ID 條件直查</dt><dd style={{ margin: 0 }}>{details.read_settings.direct_lookup ? '有對應的 API 條件／單筆路徑' : '依來源可用的查詢方式搜尋'}</dd>
        </dl>
        <div className="row-between" style={{ marginTop: 14, gap: 12, flexWrap: 'wrap' }}>
          <small className="muted" role="status" aria-live="polite">{paging?.loading ? '正在向來源 API 讀取…' : `目前顯示 ${paging?.loaded || 0} 筆實例${paging?.has_more === false && paging?.loaded ? ' · 已到最後一批' : ''}`}</small>
          <button type="button" className="primary" onClick={onLoadMore} disabled={paging?.loading || (paging?.loaded > 0 && !paging?.has_more)}>{paging?.loading ? '載入中…' : paging?.loaded ? '載入下一批' : '載入實例'}</button>
        </div>
      </section>}
      <div className="row-between" style={{ margin: '20px 0 8px' }}><h3 style={{ margin: 0 }}>對應設定 YAML</h3><div className="actions"><button onClick={copyYaml}>{copied ? '已複製' : '複製 YAML'}</button>{canEdit && <Link className="button" to={`/projects/${encodeURIComponent(projectId)}/build?tab=yaml&entity=${encodeURIComponent(concept.entity)}`}>編輯 YAML</Link>}</div></div>
      <pre className="graph-detail-yaml">{details.yaml}</pre>
    </>}
  </aside></>;
}

function VocabularyPanel({ projectId, onClose }) {
  const [items, setItems] = useState([]);
  const [keyword, setKeyword] = useState('');
  const [appliedKeyword, setAppliedKeyword] = useState('');
  const [searchRevision, setSearchRevision] = useState(0);
  const [offset, setOffset] = useState(0);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const closeButton = useRef(null);
  const pageSize = 50;
  useEffect(() => {
    const controller = new AbortController();
    setLoading(true); setError('');
    const params = new URLSearchParams({ project_id: projectId, limit: String(pageSize), offset: String(offset) });
    if (appliedKeyword) params.set('keyword', appliedKeyword);
    request(`/query/graph/vocabulary?${params}`, { signal: controller.signal })
      .then((result) => { if (!controller.signal.aborted) { setItems((current) => offset ? [...current, ...(result.items || [])] : result.items || []); setHasMore(!!result.has_more); } })
      .catch((cause) => { if (!controller.signal.aborted) setError(cause.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [projectId, appliedKeyword, offset, searchRevision]);
  useEffect(() => { closeButton.current?.focus(); }, []);
  useEffect(() => { const handle = (event) => { if (event.key === 'Escape') onClose(); }; document.addEventListener('keydown', handle); return () => document.removeEventListener('keydown', handle); }, [onClose]);
  function search(event) { event.preventDefault(); setItems([]); setOffset(0); setAppliedKeyword(keyword.trim()); setSearchRevision((value) => value + 1); }
  return <><button type="button" className="graph-detail-backdrop" aria-label="關閉詞彙表" onClick={onClose} /><aside className="graph-detail-panel graph-detail-panel--concept" role="dialog" aria-modal="true" aria-label="專案詞彙表">
    <div className="row-between"><Badge>專案詞彙表</Badge><button ref={closeButton} onClick={onClose}>關閉</button></div>
    <h2 style={{ marginTop: 20 }}>已收錄詞彙</h2>
    <p className="muted">保留各來源原始寫法與欄位位置。相似寫法分開顯示，不代表系統已判定它們相同。</p>
    <form className="actions" onSubmit={search} style={{ margin: '16px 0' }}><input value={keyword} onChange={(event) => setKeyword(event.target.value)} placeholder="搜尋詞彙或資料類型" aria-label="搜尋詞彙表" /><button type="submit">搜尋</button></form>
    {error ? <Notice error={error} /> : loading && !items.length ? <Loading text="正在讀取詞彙…" /> : !items.length ? <Empty title="目前沒有符合的詞彙">在對應設定中選取「納入詞彙表」的欄位並重新發布後，詞彙會出現在這裡。</Empty> : <>
      <div className="table-scroll"><table><thead><tr><th>原始詞值</th><th>資料類型／欄位</th><th>來源</th><th>筆數</th></tr></thead><tbody>{items.map((item) => <tr key={item.term_id}><td>{item.value}</td><td>{item.entity_label} · {item.property_label || item.property}</td><td>{item.source_name} · {item.source_table}.{item.source_column}</td><td>{item.occurrences}</td></tr>)}</tbody></table></div>
      <div className="row-between" style={{ marginTop: 14 }}><small>{items.length} 筆已載入{loading ? ' · 載入中…' : ''}</small>{hasMore && <button disabled={loading} onClick={() => setOffset((current) => current + pageSize)}>載入更多</button>}</div>
    </>}
  </aside></>;
}

function ConceptQuickEditPanel({ concept, projectId, onClose, onSaved }) {
  const [original, setOriginal] = useState(null);
  const [form, setForm] = useState(null);
  const [columns, setColumns] = useState({});
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const firstField = useRef(null);
  useEffect(() => {
    const controller = new AbortController();
    const params = new URLSearchParams({ project_id: projectId });
    request(`/query/graph/concepts/${encodeURIComponent(concept.entity)}/mapping?${params}`, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        const mapping = result.mapping || {};
        const properties = Object.entries(mapping.properties || {});
        const snapshot = {
          label: String(mapping.label || concept.entity), description: String(mapping.description || ''),
          properties: Object.fromEntries(properties.map(([name, definition]) => [name, String(definition?.label || '')])),
        };
        setOriginal(snapshot); setForm(snapshot);
        setColumns(Object.fromEntries(properties.map(([name, definition]) => [name, definition?.column || ''])));
      })
      .catch((cause) => { if (!controller.signal.aborted) setError(cause.message); })
      .finally(() => { if (!controller.signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [concept.entity, projectId]);
  const changedProperties = form ? Object.keys(form.properties).filter((name) => form.properties[name].trim() !== original.properties[name]) : [];
  const dirty = !!form && (form.label.trim() !== original.label || form.description.trim() !== original.description || changedProperties.length > 0);
  useUnsavedChanges(dirty);
  const close = useCallback(async () => {
    if (busy) return;
    if (!dirty || await confirmDialog({ title: '捨棄尚未儲存的修改？', message: '關閉後，這次修改的名稱與說明會遺失。', confirmLabel: '捨棄並關閉', danger: true })) onClose();
  }, [busy, dirty, onClose]);
  useEffect(() => { if (!loading) firstField.current?.focus(); }, [loading]);
  useEffect(() => {
    const handle = (event) => { if (event.key === 'Escape') close(); };
    document.addEventListener('keydown', handle);
    return () => document.removeEventListener('keydown', handle);
  }, [close]);
  async function save(event) {
    event.preventDefault();
    if (busy || !dirty) return;
    if (!form.label.trim()) { setError('顯示名稱不可空白。'); return; }
    setBusy(true); setError('');
    try {
      const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/graph/concepts/${encodeURIComponent(concept.entity)}/display`, {
        method: 'PATCH',
        body: JSON.stringify({ project_id: projectId, label: form.label.trim(), description: form.description.trim(),
          properties: Object.fromEntries(changedProperties.map((name) => [name, form.properties[name].trim()])), expected: original }),
      });
      onSaved(result);
    } catch (cause) { setError(cause.message); setBusy(false); }
  }
  const setProperty = (name, value) => setForm((current) => ({ ...current, properties: { ...current.properties, [name]: value } }));
  return <><button type="button" className="graph-detail-backdrop" aria-label="關閉快速編輯" onClick={close} /><aside className="graph-detail-panel graph-detail-panel--concept" role="dialog" aria-modal="true" aria-label="快速編輯概念名稱與欄位">
    <div className="row-between"><Badge>快速編輯</Badge><button type="button" disabled={busy} onClick={close}>關閉</button></div>
    <h2 style={{ marginTop: 20 }}>{concept.label || concept.entity}</h2>
    <p className="muted">只修改顯示名稱與說明。資料類型代號 <code>{concept.entity}</code>、來源欄位對應和關係不會變動；要調整這些請到「資料模型」。</p>
    {loading ? <Loading text="正在讀取對應設定…" /> : !form ? <Notice error={error} /> : <form onSubmit={save} className="graph-quick-edit">
      <label>顯示名稱<input ref={firstField} value={form.label} maxLength={200} required onChange={(event) => setForm({ ...form, label: event.target.value })} /></label>
      <label>說明<textarea rows={3} value={form.description} maxLength={1200} placeholder="這個概念代表什麼，AI 查詢時也會參考" onChange={(event) => setForm({ ...form, description: event.target.value })} /></label>
      <h3>欄位顯示名稱</h3>
      {!Object.keys(form.properties).length ? <p className="muted">這個概念沒有對應欄位。</p> : <div className="table-scroll"><table><thead><tr><th>欄位代號</th><th>來源欄位</th><th>顯示名稱</th></tr></thead><tbody>
        {Object.keys(form.properties).map((name) => <tr key={name}><td><code>{name}</code></td><td className="muted">{columns[name] || '—'}</td>
          <td><input aria-label={`${name} 的顯示名稱`} value={form.properties[name]} placeholder={name} maxLength={200} onChange={(event) => setProperty(name, event.target.value)} /></td></tr>)}
      </tbody></table></div>}
      <Notice error={error} />
      <div className="actions" style={{ marginTop: 18 }}><button type="submit" className="primary" disabled={busy || !dirty}>{busy ? '儲存中…' : '儲存並套用'}</button><button type="button" disabled={busy} onClick={close}>取消</button></div>
    </form>}
  </aside></>;
}

function FolderNameDialog({ title, initialName = '', confirmLabel, onSubmit, onClose }) {
  const [name, setName] = useState(initialName);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const input = useRef(null);
  useEffect(() => { input.current?.focus(); input.current?.select(); }, []);
  useEffect(() => {
    const handle = (event) => { if (event.key === 'Escape' && !busy) onClose(); };
    document.addEventListener('keydown', handle);
    return () => document.removeEventListener('keydown', handle);
  }, [busy, onClose]);
  async function submit(event) {
    event.preventDefault();
    if (!name.trim() || busy) return;
    setBusy(true); setError('');
    try { await onSubmit(name.trim()); } catch (cause) { setError(cause.message); setBusy(false); }
  }
  return <><button type="button" className="graph-detail-backdrop" aria-label="取消" onClick={() => !busy && onClose()} /><form className="graph-folder-dialog" role="dialog" aria-modal="true" aria-label={title} onSubmit={submit}>
    <h3>{title}</h3>
    <label>資料夾名稱<input ref={input} value={name} maxLength={80} placeholder="例如：主檔、交易、設備管理" onChange={(event) => setName(event.target.value)} /></label>
    <p className="muted"><small>資料夾會記在各概念的 Mapping 裡，立即生效，不會增加版本號。</small></p>
    <Notice error={error} />
    <div className="actions"><button type="submit" className="primary" disabled={busy || !name.trim()}>{busy ? '儲存中…' : confirmLabel}</button><button type="button" disabled={busy} onClick={onClose}>取消</button></div>
  </form></>;
}

function GraphContextMenu({ menu, onClose }) {
  const root = useRef(null);
  useEffect(() => {
    const items = () => [...(root.current?.querySelectorAll('[role="menuitem"]:not(:disabled)') || [])];
    items()[0]?.focus();
    const outside = (event) => { if (!root.current?.contains(event.target)) onClose(); };
    const keys = (event) => {
      if (event.key === 'Escape' || event.key === 'Tab') { event.preventDefault(); onClose(); return; }
      if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(event.key)) return;
      const list = items();
      if (!list.length) return;
      event.preventDefault();
      const index = list.indexOf(document.activeElement);
      const next = event.key === 'Home' ? 0 : event.key === 'End' ? list.length - 1
        : event.key === 'ArrowDown' ? (index + 1) % list.length : (index - 1 + list.length) % list.length;
      list[next].focus();
    };
    document.addEventListener('pointerdown', outside);
    document.addEventListener('keydown', keys);
    return () => { document.removeEventListener('pointerdown', outside); document.removeEventListener('keydown', keys); };
  }, [onClose]);
  return <div ref={root} className="more-menu-list graph-context-menu" role="menu" aria-label={menu.title} style={{ left: menu.x, top: menu.y }} onContextMenu={(event) => event.preventDefault()}>
    {menu.title && <div className="graph-context-menu-title" aria-hidden="true">{menu.title}</div>}
    {menu.items.map((item, index) => item.heading
      ? <div key={`heading-${index}`} className="graph-context-menu-heading" aria-hidden="true">{item.heading}</div>
      : <button key={`${item.label}-${index}`} type="button" role="menuitem" className={item.danger ? 'danger' : ''} disabled={item.disabled} onClick={() => { onClose(); item.onSelect(); }}>{item.label}</button>)}
  </div>;
}

function LazyProjectedGraph({ projectId, canEdit = false }) {
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [flow, setFlow] = useState(null);
  const [ready, setReady] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('載入資料模型…');
  const [selected, setSelected] = useState(null);
  const [conceptDetails, setConceptDetails] = useState(null);
  const [vocabularyOpen, setVocabularyOpen] = useState(false);
  const [tableEntity, setTableEntity] = useState('');
  const [tableOpen, setTableOpen] = useState(false);
  const [toolsOpen, setToolsOpen] = useState(false);
  const [table, setTable] = useState({ data: [] });
  const [tableLoading, setTableLoading] = useState(false);
  const [hiddenColumns, setHiddenColumns] = useState({});
  const [keyword, setKeyword] = useState('');
  const [locate, setLocate] = useState('');
  const [viewport, setViewport] = useState(null);
  const [activeLayout, setActiveLayout] = useState('network');
  const [reload, setReload] = useState(0);
  const [revision, setRevision] = useState('');
  const [groupPaging, setGroupPaging] = useState({});
  const [groupsOffset, setGroupsOffset] = useState(0);
  const [moreGroups, setMoreGroups] = useState(false);
  const [groupsLoading, setGroupsLoading] = useState(false);
  const [groupsError, setGroupsError] = useState('');
  const [lastGroup, setLastGroup] = useState(null);
  const [vocabularyEnabled, setVocabularyEnabled] = useState(false);
  const [entityPaging, setEntityPaging] = useState({});
  const [graphSearch, setGraphSearch] = useState('');
  const [searchEntity, setSearchEntity] = useState('');
  const [searchResults, setSearchResults] = useState([]);
  const [conceptResults, setConceptResults] = useState([]);
  const [searchBusy, setSearchBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [searchMessage, setSearchMessage] = useState('');
  const [contextMenu, setContextMenu] = useState(null);
  const [quickEdit, setQuickEdit] = useState(null);
  const [folderDialog, setFolderDialog] = useState(null);
  const [dropTarget, setDropTarget] = useState('');
  const canvas = useRef(null);
  const expanding = useRef(new Map());
  const groupRequests = useRef(new Map());
  const groupListRequest = useRef(null);
  const lifecycle = useRef(null);
  const metadata = useMemo(() => Object.fromEntries(nodes.filter((node) => node.data.kind === 'entity')
    .map(({ data }) => [data.entity, { name: data.sourceName, label: data.displayName || data.entity, color: data.color }])), [nodes]);
  const typeLegend = useMemo(() => Object.fromEntries(Object.entries(metadata).map(([entity, item]) => [entity, { name: item.label || entity, color: item.color }])), [metadata]);
  const visibleEdges = useMemo(() => {
    const visible = new Set(nodes.map((node) => node.id));
    const concepts = nodes.filter((node) => node.data.kind === 'entity');
    const conceptEdges = concepts.flatMap((node) => [
      { id: `member:${node.id}`, source: `group:${node.data.groupId}`, target: node.id, style: { stroke: '#cbd5e1' } },
      ...node.data.relations.map((edge) => ({
        id: `schema:${JSON.stringify(edge.id)}`, source: `entity:${edge.source}`, target: `entity:${edge.target}`,
        label: edge.label, style: { stroke: '#94a3b8', strokeDasharray: edge.identity_mapping ? '5 4' : undefined },
      })),
    ]);
    return [...conceptEdges, ...edges].filter((edge) => visible.has(edge.source) && visible.has(edge.target));
  }, [nodes, edges]);

  const loadGroup = useCallback(async (group, position, expectedRevision, offset = 0, entity) => {
    const active = lifecycle.current;
    if (!active || active.signal.aborted || groupRequests.current.has(group.id)) return null;
    const controller = new AbortController();
    groupRequests.current.set(group.id, controller);
    setLastGroup(group.id);
    setGroupPaging((current) => ({ ...current, [group.id]: { ...current[group.id], loading: true, error: '' } }));
    const params = new URLSearchParams({ project_id: projectId, model_revision: expectedRevision, offset });
    if (entity) params.set('entity', entity);
    try {
      const page = await request(`/query/graph/groups/${encodeURIComponent(group.id)}?${params}`, { signal: controller.signal });
      if (controller.signal.aborted || active.signal.aborted || page.model_revision !== expectedRevision) return null;
      const additions = conceptNodes(page, position, offset);
      setNodes((current) => {
        const known = new Set(current.map((node) => node.id));
        return [...current, ...additions.filter((node) => !known.has(node.id))];
      });
      setGroupPaging((current) => ({
        ...current, [group.id]: { ...current[group.id], loading: false, expanded: true,
          ...(entity ? { more: current[group.id]?.more ?? true } : { nextOffset: page.next_offset, more: page.has_more }) },
      }));
      return additions[0] || null;
    } catch (cause) {
      if (!controller.signal.aborted && !active.signal.aborted) {
        setGroupPaging((current) => ({ ...current, [group.id]: { ...current[group.id], loading: false, error: cause.message } }));
      }
      return null;
    } finally {
      if (groupRequests.current.get(group.id) === controller) groupRequests.current.delete(group.id);
    }
  }, [projectId, setNodes]);

  useEffect(() => {
    const controller = new AbortController();
    lifecycle.current = controller;
    const pending = expanding.current;
    const pendingGroups = groupRequests.current;
    setReady(false); setError(''); setSelected(null); setConceptDetails(null); setVocabularyOpen(false);
    setContextMenu(null); setQuickEdit(null); setFolderDialog(null); setDropTarget('');
    setNodes([]); setEdges([]); setGroupPaging({}); setEntityPaging({}); setLastGroup(null);
    setGroupsLoading(false); setGroupsError(''); setSearchResults([]); setConceptResults([]); setSearchMessage(''); setSearchBusy(false);
    setSearchEntity(''); setTableEntity(''); setTableOpen(false);
    let saved;
    try {
      const raw = sessionStorage.getItem(stateKey(projectId));
      if (raw && raw.length <= 2048) saved = JSON.parse(raw);
    } catch { /* Ignore corrupt cache. */ }
    const params = new URLSearchParams({ project_id: projectId });
    if (saved?.lastGroup) params.set('selected_group', saved.lastGroup);
    request(`/query/graph/groups?${params}`, { signal: controller.signal }).then((graph) => {
      if (controller.signal.aborted) return;
      const restore = saved?.revision === graph.model_revision;
      const summaries = graph.groups.map((group, index) => groupNode(group, index));
      if (graph.selected_group && !summaries.some((item) => item.data.group.id === graph.selected_group.id)) {
        summaries.push(groupNode(graph.selected_group, summaries.length));
      }
      setNodes(summaries); setRevision(graph.model_revision); setVocabularyEnabled(graph.vocabulary_enabled);
      setGroupsOffset(graph.groups.length); setMoreGroups(graph.has_more);
      setViewport(restore ? saved.viewport : null); setActiveLayout(restore ? saved.activeLayout || 'network' : 'network');
      setStatus('');
      setReady(true);
      // With a single group there is nothing to choose: open it so the data types show right away.
      const selected = (graph.selected_group && summaries.find((item) => item.data.group.id === graph.selected_group.id))
        || (summaries.length === 1 && !graph.has_more ? summaries[0] : null);
      if (selected) void loadGroup(selected.data.group, { x: selected.position.x, y: selected.position.y + 125 }, graph.model_revision);
    }).catch((e) => { if (!controller.signal.aborted) { setError(e.message); setReady(true); } });
    return () => {
      controller.abort(); groupListRequest.current?.abort(); groupListRequest.current = null;
      pending.forEach(({ controller: requestController }) => requestController.abort()); pending.clear();
      pendingGroups.forEach((requestController) => requestController.abort()); pendingGroups.clear();
    };
  }, [projectId, reload, loadGroup, setNodes, setEdges]);
  useEffect(() => {
    if (!flow || !ready) return;
    if (viewport) flow.setViewport(viewport);
    else flow.fitView({ padding: .25, maxZoom: 1.1 });
    // Restore once after loading, not after every pan or node expansion.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [flow, ready]);
  useEffect(() => {
    if (!ready || !revision) return;
    writeSnapshot(projectId, { viewport, activeLayout, revision, lastGroup });
  }, [viewport, activeLayout, revision, ready, projectId, lastGroup]);
  useEffect(() => {
    if (!tableOpen || !tableEntity) return;
    const controller = new AbortController(); setTableLoading(true); setTable({ data: [] });
    const timer = setTimeout(() => {
      const params = new URLSearchParams({ project_id: projectId, entity: tableEntity, limit: '50', keyword });
      request(`/query/graph/projection/records?${params}`, { signal: controller.signal }).then((result) => { if (!controller.signal.aborted) setTable(result); })
        .catch((e) => { if (!controller.signal.aborted) setError(e.message); })
        .finally(() => { if (!controller.signal.aborted) setTableLoading(false); });
    }, 250);
    return () => { clearTimeout(timer); controller.abort(); };
  }, [projectId, tableEntity, tableOpen, keyword]);

  async function loadMoreGroups() {
    if (groupListRequest.current) return;
    const active = lifecycle.current;
    const controller = new AbortController();
    groupListRequest.current = controller;
    setGroupsLoading(true); setGroupsError('');
    try {
      const params = new URLSearchParams({ project_id: projectId, model_revision: revision, offset: groupsOffset });
      const page = await request(`/query/graph/groups?${params}`, { signal: controller.signal });
      if (controller.signal.aborted || active.signal.aborted) return;
      setNodes((current) => {
        const known = new Set(current.map((node) => node.id));
        return [...current, ...page.groups.map((group, index) => groupNode(group, groupsOffset + index)).filter((node) => !known.has(node.id))];
      });
      setGroupsOffset(groupsOffset + page.groups.length);
      setMoreGroups(page.has_more);
    } catch (cause) {
      if (!controller.signal.aborted && !active.signal.aborted) setGroupsError(cause.message);
    } finally {
      if (groupListRequest.current === controller) {
        groupListRequest.current = null;
        setGroupsLoading(false);
      }
    }
  }

  async function expandGroup(node, offset = 0) {
    const bottom = nodes.reduce((value, item) => Math.max(value, item.position.y), 0);
    const first = await loadGroup(node.data.group, { x: node.position.x, y: bottom + 125 }, revision, offset);
    if (first) flow?.setCenter(first.position.x + 105, first.position.y + 45, { zoom: flow.getZoom() });
  }

  function toggleGroup(node) {
    const id = node.data.group.id;
    const page = groupPaging[id];
    if (!page?.expanded && !page?.loading) return expandGroup(node);
    groupRequests.current.get(id)?.abort();
    groupRequests.current.delete(id);
    for (const [nodeId, pending] of expanding.current) {
      if (pending.groupId === id) {
        pending.controller.abort();
        expanding.current.delete(nodeId);
      }
    }
    const removed = new Set(nodes.filter((item) => item.data.groupId === id).map((item) => item.id));
    setNodes((current) => current.filter((item) => item.data.groupId !== id));
    setEdges((current) => current.filter((edge) => !removed.has(edge.source) && !removed.has(edge.target)));
    setEntityPaging((current) => Object.fromEntries(Object.entries(current).filter(([entity]) => !removed.has(`entity:${entity}`))));
    if (selected?.data.groupId === id) setSelected(null);
    if (conceptDetails?.groupId === id) setConceptDetails(null);
    if (removed.has(`entity:${tableEntity}`)) { setTableEntity(''); setTableOpen(false); }
    if (removed.has(`entity:${searchEntity}`)) setSearchEntity('');
    setGroupPaging((current) => ({ ...current, [id]: {} }));
    setLastGroup(null);
    setStatus(`已收合 ${node.data.displayName}。`);
  }

  async function expandNode(node, loadNextBatch = false) {
    if (expanding.current.has(node.id)) return;
    const isEntity = node.data.kind === 'entity';
    const pageState = isEntity ? entityPaging[node.data.entity] : null;
    if (isEntity && !loadNextBatch && pageState?.loaded) {
      setStatus(`${node.data.displayName} 已載入 ${pageState.loaded} 筆；右鍵查看並載入下一批。`);
      return;
    }
    if (isEntity && loadNextBatch && pageState?.has_more === false) return;
    const offset = isEntity && loadNextBatch ? (pageState?.next_offset || 0) : 0;
    const controller = new AbortController();
    expanding.current.set(node.id, { controller, groupId: node.data.groupId });
    setError(''); setStatus(`正在展開 ${node.data.displayName}…`);
    if (isEntity) setEntityPaging((current) => ({ ...current, [node.data.entity]: { ...(current[node.data.entity] || {}), loading: true } }));
    const params = new URLSearchParams({ project_id: projectId, entity: node.data.entity });
    if (isEntity) { params.set('limit', '50'); params.set('offset', String(offset)); }
    else params.set('source_id', node.data.source_id);
    try {
      const graph = await request(`/query/graph/projection/${isEntity ? 'entity' : 'neighbors'}?${params}`, { signal: controller.signal });
      if (controller.signal.aborted) return;
      const replacedNodeIds = new Set(loadNextBatch && isEntity
        ? nodes.filter((item) => item.data.kind === 'record' && item.data.entity === node.data.entity).map((item) => item.id)
        : []);
      setNodes((current) => {
        const remaining = replacedNodeIds.size ? current.filter((item) => !replacedNodeIds.has(item.id)) : current;
        const known = new Set(remaining.map((item) => item.id));
        const additions = graph.nodes.filter((item) => { if (known.has(item.id)) return false; known.add(item.id); return true; });
        const baseY = remaining.reduce((value, item) => Math.max(value, item.position.y), 0) + 150;
        return [...remaining, ...additions.map((item, index) => displayNode({ id: item.id, position: { x: node.position.x + (index % 3) * 245, y: baseY + Math.floor(index / 3) * 130 }, data: { ...item, kind: 'record', groupId: node.data.groupId, displayName: item.label, sourceName: metadata[item.entity]?.name }, style: { width: 210, border: `1px solid ${metadata[item.entity]?.color || palette[0]}`, borderLeft: `4px solid ${metadata[item.entity]?.color || palette[0]}`, borderRadius: 10, background: 'var(--surface)' } }))];
      });
      const relationEdges = graph.edges.map((edge) => ({ ...edge, label: edge.type, type: 'default' }));
      if (isEntity) relationEdges.push(...graph.nodes.map((item) => ({ id: `${node.id}:${item.id}`, source: node.id, target: item.id, className: 'instance-edge' })));
      setEdges((current) => {
        const remaining = replacedNodeIds.size
          ? current.filter((item) => !replacedNodeIds.has(item.source) && !replacedNodeIds.has(item.target))
          : current;
        const known = new Set(remaining.map((item) => item.id));
        return [...remaining, ...relationEdges.filter((item) => { if (known.has(item.id)) return false; known.add(item.id); return true; })];
      });
      if (replacedNodeIds.size) setSelected((current) => current && replacedNodeIds.has(current.id) ? null : current);
      if (isEntity) {
        const pagination = graph.pagination || { offset, limit: 50, returned: graph.nodes.length, next_offset: offset + graph.nodes.length, has_more: false };
        setEntityPaging((current) => {
          const loaded = pagination.returned;
          return { ...current, [node.data.entity]: { loaded, next_offset: pagination.next_offset, has_more: pagination.has_more, batch_size: pagination.limit, loading: false } };
        });
        setStatus(`${loadNextBatch ? '已切換至' : '已載入'} ${graph.nodes.length} 筆 ${node.data.displayName} 實例${graph.pagination?.has_more ? '；可載入下一批。' : '，已到最後一批。'}`);
      } else setStatus(`已讀取 ${graph.nodes.length} 個節點、${graph.edges.length} 條資料關係。`);
    } catch (e) {
      if (controller.signal.aborted) return;
      if (isEntity) setEntityPaging((current) => ({ ...current, [node.data.entity]: { ...(current[node.data.entity] || {}), loading: false } }));
      if (e.name !== 'AbortError') setError(e.message);
    }
    finally { if (expanding.current.get(node.id)?.controller === controller) expanding.current.delete(node.id); }
  }
  async function click(event, node) {
    if (event?.target?.closest?.('[data-node-details]')) return openConceptDetails(event, node);
    if (node.data.kind === 'group') return toggleGroup(node);
    if (tableOpen) { setTableEntity(node.data.entity); setKeyword(''); }
    if (node.data.kind !== 'entity') setSelected(node);
    await expandNode(node);
  }
  function openConceptDetails(event, node) {
    event?.preventDefault();
    if (node.data.kind === 'entity') setConceptDetails({ entity: node.data.entity, label: node.data.displayName, sourceName: node.data.sourceName, groupId: node.data.groupId });
  }
  const builderGraphPath = `/builder/projects/${encodeURIComponent(projectId)}/graph`;
  const folderNodes = nodes.filter((node) => node.data.kind === 'group' && node.data.group.kind === 'folder');
  function menuPosition(event) {
    const rect = canvas.current?.getBoundingClientRect() || { left: 0, top: 0, width: 0, height: 0 };
    const x = event.clientX - rect.left, y = event.clientY - rect.top;
    return { x: Math.max(8, Math.min(x, rect.width - 240)), y: Math.max(8, Math.min(y, rect.height - 280)) };
  }
  function openNodeMenu(event, node) {
    event.preventDefault();
    const position = menuPosition(event);
    let items;
    if (node.data.kind === 'entity') {
      const current = nodes.find((item) => item.id === `group:${node.data.groupId}`);
      const inFolder = current?.data.group.kind === 'folder';
      const targets = folderNodes.filter((folder) => folder.data.group.id !== node.data.groupId);
      items = [
        canEdit && { label: '快速編輯名稱與欄位…', onSelect: () => openQuickEdit(node) },
        { label: '查看欄位與對應設定', onSelect: () => openConceptDetails(null, node) },
        ...(canEdit && targets.length ? [{ heading: '移到資料夾' }, ...targets.slice(0, 12).map((folder) => ({ label: folder.data.displayName, onSelect: () => moveConcept(node, folder) }))] : []),
        canEdit && inFolder && { label: `移出「${current.data.displayName}」`, onSelect: () => moveConcept(node, null) },
        canEdit && !targets.length && { label: '新增資料夾並移入…', onSelect: () => setFolderDialog({ mode: 'create', concept: node }) },
      ];
    } else if (node.data.kind === 'group') {
      const folder = node.data.group.kind === 'folder';
      const page = groupPaging[node.data.group.id];
      items = [
        { label: page?.expanded || page?.loading ? '收合' : '展開', onSelect: () => toggleGroup(node) },
        canEdit && folder && { label: '重新命名…', onSelect: () => setFolderDialog({ mode: 'rename', node }) },
        canEdit && folder && { label: '刪除資料夾', danger: true, onSelect: () => deleteFolder(node) },
      ];
    } else {
      items = [{ label: '查看資料', onSelect: () => setSelected(node) }];
    }
    setContextMenu({ ...position, title: node.data.displayName, items: items.filter(Boolean) });
  }
  function openPaneMenu(event) {
    event.preventDefault();
    const position = menuPosition(event);
    const flowPosition = flow?.screenToFlowPosition({ x: event.clientX, y: event.clientY });
    setContextMenu({ ...position, title: '圖譜', items: [
      canEdit && { label: '新增資料夾…', onSelect: () => setFolderDialog({ mode: 'create', position: flowPosition }) },
      { label: '適合視窗', onSelect: () => flow?.fitView({ padding: .25 }) },
      { label: '重新載入', onSelect: reset },
    ].filter(Boolean) });
  }
  function openQuickEdit(node) {
    setConceptDetails(null); setSelected(null);
    setQuickEdit({ entity: node.data.entity, label: node.data.displayName });
  }
  function quickEditSaved(result) {
    setQuickEdit(null);
    setRevision(result.model_revision);
    setNodes((current) => current.map((item) => item.id === `entity:${result.entity}` ? displayNode({ ...item, data: { ...item.data, displayName: result.label } }) : item));
    if (result.published_version) window.dispatchEvent(new Event('project-updated'));
    const message = !result.changed?.length ? '沒有需要儲存的變更。'
      : result.published_version ? `已套用「${result.label}」，已更新發布中的 v${result.published_version.version}。`
        : result.draft_pending ? `已套用「${result.label}」。專案另有尚未發布的模型變更，下次發布時會一起記入版本。` : `已套用「${result.label}」。`;
    setStatus(message); toast(message);
  }
  // Remove concept or record nodes from the canvas along with what depends on them.
  function hideNodes(removed) {
    if (!removed.size) return;
    setEdges((current) => current.filter((edge) => !removed.has(edge.source) && !removed.has(edge.target)));
    setEntityPaging((current) => Object.fromEntries(Object.entries(current).filter(([entity]) => !removed.has(`entity:${entity}`))));
    setSelected((current) => current && removed.has(current.id) ? null : current);
    setConceptDetails((current) => current && removed.has(`entity:${current.entity}`) ? null : current);
    if (removed.has(`entity:${tableEntity}`)) { setTableEntity(''); setTableOpen(false); }
    if (removed.has(`entity:${searchEntity}`)) setSearchEntity('');
  }
  async function moveConcept(node, target) {
    const label = node.data.displayName;
    let result;
    try {
      result = await request(`${builderGraphPath}/concepts/${encodeURIComponent(node.data.entity)}/folder`, {
        method: 'PUT', body: JSON.stringify({ project_id: projectId, folder_id: target ? target.data.group.id : null }),
      });
    } catch (cause) { setStatus(`無法移動「${label}」：${cause.message}`); return; }
    const { group } = result;
    const previous = result.previous_group || { id: node.data.groupId, member_count: 0, kind: null };
    const targetId = `group:${group.id}`, previousId = `group:${previous.id}`;
    const show = !!groupPaging[group.id]?.expanded;
    const dropPreviousGroup = previous.member_count === 0 && previous.kind !== 'folder';
    const removed = show ? new Set() : new Set(nodes.filter((item) => item.id === node.id || (item.data.kind === 'record' && item.data.entity === node.data.entity)).map((item) => item.id));
    setRevision(result.model_revision);
    setNodes((current) => {
      let next = current.map((item) => item.id === previousId ? updateGroupNode(item, previous) : item.id === targetId ? updateGroupNode(item, group) : item);
      if (!next.some((item) => item.id === targetId)) next.push(groupNode(group, next.filter((item) => item.data.kind === 'group').length));
      if (dropPreviousGroup) next = next.filter((item) => item.id !== previousId);
      if (!show) return next.filter((item) => !removed.has(item.id));
      const anchor = next.find((item) => item.id === targetId);
      return next.map((item) => {
        if (item.id === node.id) {
          const overlaps = Math.abs(item.position.x - anchor.position.x) < 210 && Math.abs(item.position.y - anchor.position.y) < 90;
          return { ...item, position: overlaps ? { x: anchor.position.x, y: anchor.position.y + 115 } : item.position, data: { ...item.data, groupId: group.id } };
        }
        return item.data.kind === 'record' && item.data.entity === node.data.entity ? { ...item, data: { ...item.data, groupId: group.id } } : item;
      });
    });
    hideNodes(removed);
    setGroupPaging((current) => {
      const next = { ...current };
      if (dropPreviousGroup) delete next[previous.id];
      else if (next[previous.id]?.nextOffset) next[previous.id] = { ...next[previous.id], nextOffset: next[previous.id].nextOffset - 1 };
      return next;
    });
    if (dropPreviousGroup && lastGroup === previous.id) setLastGroup(null);
    setStatus(!target ? `已把「${label}」移出資料夾，回到「${group.label}」。`
      : show ? `已把「${label}」移到「${group.label}」。` : `已把「${label}」收進「${group.label}」；展開資料夾即可看到。`);
  }
  function dragTargetFor(node) {
    if (!canEdit || node.data.kind !== 'entity' || !flow) return null;
    return flow.getIntersectingNodes(node).find((item) => item.data?.kind === 'group' && item.id !== `group:${node.data.groupId}`) || null;
  }
  function dragConcept(_, node) {
    const id = dragTargetFor(node)?.id || '';
    if (id !== dropTarget) setDropTarget(id);
  }
  function dropConcept(_, node) {
    const target = dragTargetFor(node);
    setDropTarget('');
    if (!target) return;
    if (target.data.group.kind === 'folder') return moveConcept(node, target);
    const current = nodes.find((item) => item.id === `group:${node.data.groupId}`);
    if (current?.data.group.kind === 'folder') return moveConcept(node, null);
    setStatus('概念只能拖進資料夾；原本的分組由資料來源決定。可在空白處按右鍵新增資料夾。');
  }
  async function createFolder(name, { position, concept } = {}) {
    const result = await request(`${builderGraphPath}/folders`, { method: 'POST', body: JSON.stringify({ project_id: projectId, name }) });
    const node = groupNode(result.group, nodes.filter((item) => item.data.kind === 'group').length, position);
    setNodes((current) => [...current, node]);
    setRevision(result.model_revision);
    setFolderDialog(null);
    setStatus(`已新增資料夾「${result.group.label}」；把概念拖進資料夾即可收納。`);
    if (concept) await moveConcept(concept, node);
  }
  async function renameFolder(node, name) {
    const result = await request(`${builderGraphPath}/folders/${encodeURIComponent(node.data.group.id)}`, { method: 'PATCH', body: JSON.stringify({ project_id: projectId, name }) });
    setNodes((current) => current.map((item) => item.id === node.id ? updateGroupNode(item, result.group) : item));
    setRevision(result.model_revision);
    setFolderDialog(null);
    setStatus(`資料夾已改名為「${result.group.label}」。`);
  }
  async function deleteFolder(node) {
    const count = node.data.memberCount;
    if (!await confirmDialog({ title: `刪除資料夾「${node.data.displayName}」？`, message: count ? `裡面的 ${count} 個概念會回到原本的分組。` : '這個資料夾是空的。', confirmLabel: '刪除資料夾', danger: true })) return;
    try {
      await request(`${builderGraphPath}/folders/${encodeURIComponent(node.data.group.id)}`, { method: 'DELETE' });
      toast(`已刪除資料夾「${node.data.displayName}」。`);
      reset();
    } catch (cause) { setStatus(`刪除失敗：${cause.message}`); }
  }
  function loadNextEntityBatch(entity) {
    const node = nodes.find((item) => item.data.kind === 'entity' && item.data.entity === entity);
    if (node) return expandNode(node, true);
  }
  async function searchGraph(event) {
    event?.preventDefault();
    const query = graphSearch.trim();
    if (!query) { setSearchMessage('請輸入要找的概念或實例。'); setSearchResults([]); setConceptResults([]); return; }
    const active = lifecycle.current;
    setSearchBusy(true); setSearchMessage('');
    // Concepts come from the graph index and never touch a data source; an
    // entity filter means the person is looking for instances only.
    const conceptRequest = searchEntity ? Promise.resolve(null)
      : request(`/query/graph/concepts/search?${new URLSearchParams({ project_id: projectId, keyword: query, limit: '20' })}`, { signal: active.signal });
    const instanceParams = new URLSearchParams({ project_id: projectId, keyword: query, limit: '30', include_group: 'true' });
    if (searchEntity) instanceParams.set('entity', searchEntity);
    const instanceRequest = query.length < 2 ? Promise.resolve(null) : request(`/query/graph/projection/search?${instanceParams}`, { signal: active.signal });
    const [concepts, instances] = await Promise.allSettled([conceptRequest, instanceRequest]);
    if (active.signal.aborted) return;
    setSearchBusy(false);
    const stale = [concepts, instances].some((item) => item.status === 'fulfilled' && item.value && item.value.model_revision !== revision);
    if (stale) { setSearchResults([]); setConceptResults([]); setSearchMessage('專案模型已變更，請重新載入圖譜。'); return; }
    const conceptList = concepts.status === 'fulfilled' ? concepts.value?.concepts || [] : [];
    const instanceList = instances.status === 'fulfilled' ? instances.value?.nodes || [] : [];
    setConceptResults(conceptList); setSearchResults(instanceList);
    const parts = [];
    if (conceptList.length) parts.push(`${conceptList.length} 個概念`);
    if (instanceList.length) parts.push(`${instanceList.length} 筆實例`);
    const failure = instances.status === 'rejected' ? `實例搜尋失敗：${instances.reason?.message || '請稍後再試'}` : concepts.status === 'rejected' ? `概念搜尋失敗：${concepts.reason?.message || '請稍後再試'}` : '';
    setSearchMessage(parts.length ? `找到 ${parts.join('、')}；選取結果可載入並定位到圖譜。${failure ? ` ${failure}` : ''}`
      : failure || (query.length < 2 ? '沒有符合的概念；搜尋實例請輸入至少 2 個字元。' : '沒有符合的概念或實例；實例只搜尋勾選「允許搜尋」的欄位。'));
  }
  function highlightConcept(nodeId) {
    setNodes((current) => current.map((node) => node.id === nodeId
      ? { ...node, className: `${(node.className || '').replace(' graph-search-hit', '')} graph-search-hit` }
      : node.className?.includes('graph-search-hit') ? { ...node, className: node.className.replace(' graph-search-hit', '') } : node));
  }
  async function openConceptResult(result) {
    const nodeId = `entity:${result.entity}`;
    let concept = nodes.find((node) => node.id === nodeId);
    if (!concept) {
      const active = lifecycle.current;
      const group = nodes.find((node) => node.id === `group:${result.group.id}`) || groupNode(result.group, nodes.filter((node) => node.data.kind === 'group').length);
      setNodes((current) => current.some((node) => node.id === group.id) ? current : [...current, group]);
      setLastGroup(result.group.id);
      const bottom = nodes.reduce((value, node) => Math.max(value, node.position.y), group.position.y);
      concept = await loadGroup(result.group, { x: group.position.x, y: bottom + 125 }, revision, 0, result.entity);
      if (active.signal.aborted) return;
      if (!concept) { setSearchMessage(`無法載入「${result.label}」，請重新載入圖譜後再試。`); return; }
    }
    highlightConcept(nodeId);
    flow?.setCenter(concept.position.x + 105, concept.position.y + 45, { zoom: 1.2, duration: 500 });
    setSearchMessage(`已定位到「${result.label}」（${result.group.label}）。點一下可展開實例。`);
  }
  async function openSearchResult(result) {
    const existing = nodes.find((node) => node.id === result.id);
    if (existing) {
      flow?.setCenter(existing.position.x + 105, existing.position.y + 45, { zoom: 1.2, duration: 500 });
      setNodes((current) => current.map((node) => node.id === result.id ? { ...node, style: { ...node.style, border: '3px solid var(--warning)', boxShadow: '0 0 0 5px #fce6cb' } } : node));
      setSelected(existing);
      await expandNode(existing);
      return;
    }
    if (!result.group) { setSearchMessage('找不到這筆實例的分組，請重新載入圖譜。'); return; }
    const active = lifecycle.current;
    const group = nodes.find((node) => node.id === `group:${result.group.id}`) || groupNode(result.group, groupsOffset);
    setNodes((current) => current.some((node) => node.id === group.id) ? current : [...current, group]);
    setLastGroup(result.group.id);
    let concept = nodes.find((node) => node.id === `entity:${result.entity}`);
    if (!concept) {
      const bottom = nodes.reduce((value, node) => Math.max(value, node.position.y), group.position.y);
      concept = await loadGroup(result.group, { x: group.position.x, y: bottom + 125 }, revision, 0, result.entity);
      if (!concept || active.signal.aborted) return;
    }
    const position = { x: concept.position.x + 245, y: concept.position.y };
    const item = displayNode({ id: result.id, position, data: { ...result, kind: 'record', groupId: result.group.id, displayName: result.label, sourceName: concept.data.sourceName }, style: { width: 210, border: '3px solid var(--warning)', boxShadow: '0 0 0 5px #fce6cb', borderRadius: 10, background: 'var(--surface)' } });
    setNodes((current) => current.some((node) => node.id === item.id) ? current : [...current, item]);
    setEdges((current) => current.some((edge) => edge.source === concept.id && edge.target === item.id)
      ? current : [...current, { id: `instance:${JSON.stringify([concept.id, item.id])}`, source: concept.id, target: item.id, className: 'instance-edge' }]);
    setSelected(item);
    flow?.setCenter(position.x + 105, position.y + 45, { zoom: 1.2, duration: 500 });
    await expandNode(item);
  }
  function arrange(kind) {
    setActiveLayout(kind);
    setNodes((current) => current.map((node, index) => {
      const level = node.data.kind === 'group' ? 0 : node.data.kind === 'entity' ? 1 : 2;
      const angle = index / Math.max(current.length, 1) * Math.PI * 2;
      const position = kind === 'radial' ? { x: 500 + Math.cos(angle) * 380, y: 400 + Math.sin(angle) * 320 }
        : kind === 'tree' ? { x: 80 + level * 330, y: 50 + index * 110 } : { x: 70 + index % 4 * 245, y: 70 + Math.floor(index / 4) * 130 };
      return { ...node, position };
    }));
  }
  function save(nodeId, row, label) {
    const update = (node) => node.id === nodeId ? displayNode({ ...node, data: { ...node.data, properties: row, displayName: label } }) : node;
    setNodes((current) => current.map(update)); setSelected((current) => current ? update(current) : current);
    setTable((current) => ({ ...current, data: current.data.map((item) => `${tableEntity}:${item[current.primary_key]}` === nodeId ? row : item) }));
    setStatus('資料已儲存至原始來源。');
  }
  function reset() {
    try { sessionStorage.removeItem(stateKey(projectId)); } catch { /* Optional cache. */ }
    setEntityPaging({});
    setReady(false); setReload((value) => value + 1);
  }
  async function downloadGraphPng() {
    if (exporting || !nodes.length) return;
    setExporting(true); setStatus('正在產生圖譜 PNG…');
    let svgUrl;
    try {
      const svg = createGraphExportSvg(nodes, visibleEdges, metadata);
      svgUrl = URL.createObjectURL(new Blob([svg], { type: 'image/svg+xml;charset=utf-8' }));
      const image = new Image();
      await new Promise((resolve, reject) => {
        image.onload = resolve;
        image.onerror = () => reject(new Error('瀏覽器無法產生圖譜預覽。'));
        image.src = svgUrl;
      });
      const maxPixels = 32_000_000;
      const scale = Math.min(2, 12000 / image.width, 12000 / image.height, Math.sqrt(maxPixels / (image.width * image.height)));
      const canvas = document.createElement('canvas');
      canvas.width = Math.max(1, Math.floor(image.width * scale));
      canvas.height = Math.max(1, Math.floor(image.height * scale));
      const context = canvas.getContext('2d');
      if (!context) throw new Error('瀏覽器無法建立圖片畫布。');
      context.fillStyle = '#f7fafb'; context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(image, 0, 0, canvas.width, canvas.height);
      const png = await new Promise((resolve, reject) => canvas.toBlob((blob) => blob ? resolve(blob) : reject(new Error('PNG 圖片輸出失敗。')), 'image/png'));
      const downloadUrl = URL.createObjectURL(png);
      const link = document.createElement('a');
      link.href = downloadUrl;
      link.download = `knowledge-graph-${new Date().toISOString().replace(/[:.]/g, '-')}.png`;
      document.body.appendChild(link); link.click(); link.remove();
      setTimeout(() => URL.revokeObjectURL(downloadUrl), 1000);
      setStatus(`已下載圖譜 PNG（${nodes.length} 個節點、${visibleEdges.length} 條連線）。`);
    } catch (cause) {
      setStatus(`下載失敗：${cause.message || '無法產生圖譜 PNG。'}`);
    } finally {
      if (svgUrl) URL.revokeObjectURL(svgUrl);
      setExporting(false);
    }
  }
  const selectedGroup = nodes.find((node) => node.id === `group:${lastGroup}`);
  const selectedGroupPage = groupPaging[lastGroup];
  const groupNodes = nodes.filter((node) => node.data.kind === 'group');
  const renderedNodes = dropTarget ? nodes.map((node) => node.id === dropTarget ? { ...node, className: `${node.className || ''} graph-drop-target` } : node) : nodes;
  return <div className="graph-workspace" aria-busy={!ready} style={{ display: 'flex', flexDirection: 'column', width: '100%', height: '100%', minHeight: 0 }}>
    <div className={`graph-toolbar${toolsOpen ? ' tools-open' : ''}`}>
      <div className="graph-toolbar-row">
        <div className="graph-toolbar-title"><h1>知識圖譜</h1><small>{nodes.length} 個節點 · {visibleEdges.length} 條連線</small></div>
        <div className="graph-toolbar-actions">
          <div className="segmented" role="group" aria-label="圖譜版面">{[['network', '網路'], ['tree', '分層'], ['radial', '環狀']].map(([value, label]) => <button key={value} type="button" aria-pressed={activeLayout === value} className={activeLayout === value ? 'active' : ''} onClick={() => arrange(value)}>{label}</button>)}</div>
          <span className="toolbar-divider" aria-hidden="true" />
          <button type="button" className="toolbar-button graph-tools-toggle" aria-expanded={toolsOpen} onClick={() => setToolsOpen(!toolsOpen)}>{toolsOpen ? '收起搜尋' : '搜尋與分組'}</button>
          <button type="button" className="toolbar-button" aria-pressed={tableOpen} disabled={!Object.keys(metadata).length && !tableOpen} onClick={() => { setTableOpen(!tableOpen); if (!tableEntity) setTableEntity(Object.keys(metadata)[0] || ''); }}>實例列表</button>
          {vocabularyEnabled && <button type="button" className="toolbar-button" onClick={() => setVocabularyOpen(true)}>詞彙表</button>}
          <button type="button" className="toolbar-button" onClick={() => flow?.fitView({ padding: .25 })}>適合視窗</button>
          <button type="button" className="toolbar-button" onClick={downloadGraphPng} disabled={!ready || !nodes.length || exporting}>{exporting ? '產生中…' : '下載 PNG'}</button>
          <button type="button" className="toolbar-button" onClick={reset}>重新載入</button>
        </div>
      </div>
      {!!groupNodes.length && <div className="graph-toolbar-row graph-group-row">
        <select aria-label="選擇圖譜分組" value={lastGroup || ''} onChange={(event) => setLastGroup(event.target.value || null)}>
          <option value="">選擇分組</option>
          {groupNodes.map((node) => <option key={node.id} value={node.data.group.id}>{node.data.displayName}</option>)}
        </select>
        {selectedGroup && <button type="button" aria-expanded={!!selectedGroupPage?.expanded}
          onClick={() => toggleGroup(selectedGroup)}>{selectedGroupPage?.loading ? '取消載入' : selectedGroupPage?.expanded ? '收合分組' : selectedGroupPage?.error ? '重試展開' : '展開分組'}</button>}
        {selectedGroup && selectedGroupPage?.more && <button type="button" disabled={selectedGroupPage.loading}
          onClick={() => expandGroup(selectedGroup, selectedGroupPage.nextOffset || 0)}>{selectedGroupPage.error ? '重試載入概念' : '載入更多概念'}</button>}
        {moreGroups && <button type="button" disabled={groupsLoading} onClick={loadMoreGroups}>{groupsLoading ? '載入分組中…' : '載入更多分組'}</button>}
        {(groupsError || selectedGroupPage?.error) && <small role="alert">{groupsError || selectedGroupPage?.error}</small>}
      </div>}
      <div className="graph-toolbar-row graph-search-row">
        <form onSubmit={searchGraph} className="graph-search" aria-label="搜尋圖譜概念與實例" aria-busy={searchBusy}>
          <input aria-label="搜尋概念或實例" placeholder="搜尋概念或實例（含未載入的）…" value={graphSearch} onChange={(event) => setGraphSearch(event.target.value)} />
          <select aria-label="搜尋資料類型" title="選擇資料類型時只搜尋該類型的實例" value={searchEntity} onChange={(event) => setSearchEntity(event.target.value)}><option value="">概念與所有實例</option>{Object.keys(metadata).map((entity) => <option key={entity} value={entity}>{entity}</option>)}</select>
          <button type="submit" className="toolbar-button" disabled={searchBusy}>{searchBusy ? '搜尋中…' : '搜尋'}</button>
        </form>
        <div className="graph-locate"><select aria-label="定位節點" value={locate} onChange={(event) => { setLocate(event.target.value); const node = nodes.find((item) => item.id === event.target.value); if (node) flow?.fitView({ nodes: [node], maxZoom: 1.3, padding: .5 }); }}><option value="">定位節點…</option>{nodes.map((node) => <option key={node.id} value={node.id}>{node.data.displayName} · {node.data.kind === 'group' ? '分組' : node.data.entity}</option>)}</select></div>
      </div>
      <div className="graph-status-row"><small role="status">{searchMessage || status || (canEdit ? '點概念展開實例；按右鍵可快速編輯名稱、查看對應設定，或在空白處新增資料夾。' : '點概念展開實例；點節點上的 i 或按右鍵查看欄位與對應設定。')}</small><GraphSourceLegend key={projectId} metadata={typeLegend} /></div>
      {!!conceptResults.length && <div className="actions graph-search-results" aria-label="概念搜尋結果">{conceptResults.map((item) => <button type="button" key={item.entity} onClick={() => openConceptResult(item)}><span className="graph-search-kind">概念</span>{item.label} <small>· {item.group?.label || '未分組'}{item.source_table ? ` / ${item.source_table}` : ''}</small></button>)}</div>}
      {!!searchResults.length && <div className="actions" style={{ marginTop: 8, flexWrap: 'wrap' }} aria-label="圖譜搜尋結果">{searchResults.map((item) => <button type="button" key={item.id} onClick={() => openSearchResult(item)}>{item.label} <small>· {item.group?.label || '未分組'} / {item.entity}</small></button>)}</div>}
      {error && <Notice error={error} onRetry={reset} />}
    </div>
    <div ref={canvas} className="graph-canvas-workspace" style={{ flex: 1, minHeight: 160, position: 'relative' }}>
      {!ready ? <Loading text="正在載入圖譜…" /> : !nodes.length ? !error && <Empty title="還沒有可探索的資料類型">請先到資料模型建立資料類型。</Empty> : <ReactFlow nodes={renderedNodes} edges={visibleEdges} onlyRenderVisibleElements onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onNodeClick={click} onNodeContextMenu={openNodeMenu} onPaneContextMenu={openPaneMenu} onNodeDrag={canEdit ? dragConcept : undefined} onNodeDragStop={canEdit ? dropConcept : undefined} onPaneClick={() => setContextMenu(null)} onMoveStart={() => setContextMenu(null)} onInit={setFlow} onMoveEnd={(_, value) => setViewport(value)} fitView={!viewport} fitViewOptions={{ padding: .25, maxZoom: 1.1 }}><Controls /><MiniMap pannable zoomable ariaLabel="圖譜小地圖" nodeColor={(node) => graphNodeColor(node, metadata)} nodeStrokeWidth={0} maskColor="rgba(23, 44, 59, .08)" /><Background /></ReactFlow>}
      {selected && <InstancePanel key={selected.id} node={selected} projectId={projectId} onClose={() => setSelected(null)} onSave={save} />}
      {conceptDetails && <ConceptMappingPanel key={conceptDetails.entity} concept={conceptDetails} projectId={projectId} canEdit={canEdit} paging={entityPaging[conceptDetails.entity]} onLoadMore={() => loadNextEntityBatch(conceptDetails.entity)} onClose={() => setConceptDetails(null)} />}
      {vocabularyOpen && <VocabularyPanel projectId={projectId} onClose={() => setVocabularyOpen(false)} />}
      {quickEdit && <ConceptQuickEditPanel key={quickEdit.entity} concept={quickEdit} projectId={projectId} onClose={() => setQuickEdit(null)} onSaved={quickEditSaved} />}
      {folderDialog && <FolderNameDialog title={folderDialog.mode === 'rename' ? '重新命名資料夾' : folderDialog.concept ? `新增資料夾並移入「${folderDialog.concept.data.displayName}」` : '新增資料夾'}
        initialName={folderDialog.mode === 'rename' ? folderDialog.node.data.displayName : ''} confirmLabel={folderDialog.mode === 'rename' ? '儲存名稱' : '建立資料夾'}
        onSubmit={(name) => folderDialog.mode === 'rename' ? renameFolder(folderDialog.node, name) : createFolder(name, folderDialog)} onClose={() => setFolderDialog(null)} />}
      {contextMenu && <GraphContextMenu menu={contextMenu} onClose={() => setContextMenu(null)} />}
    </div>
      {tableOpen && <section className="graph-table-panel">
      <div className="row-between"><div className="actions"><select aria-label="列表資料類型" value={tableEntity} onChange={(event) => { setTableEntity(event.target.value); setKeyword(''); }}><option value="">選擇資料類型</option>{Object.keys(metadata).map((entity) => <option key={entity}>{entity}</option>)}</select><input aria-label="搜尋實例" placeholder="搜尋映射欄位" value={keyword} onChange={(event) => setKeyword(event.target.value)} /><small>最多顯示 50 筆 · 已載入 {table.data.length} 筆</small></div><button onClick={() => setTableOpen(false)}>關閉列表</button></div>
      {tableLoading ? <Loading /> : !table.data.length ? <Empty title="沒有符合的資料">可清除搜尋條件或選擇其他資料類型。</Empty> : <><details className="graph-column-picker"><summary>顯示欄位</summary><div>{Object.keys(table.data[0]).map((field) => <label key={field}><input type="checkbox" checked={!(hiddenColumns[tableEntity] || []).includes(field)} onChange={(event) => setHiddenColumns((current) => ({ ...current, [tableEntity]: event.target.checked ? (current[tableEntity] || []).filter((item) => item !== field) : [...(current[tableEntity] || []), field] }))} />{field}</label>)}</div></details><div className="table-scroll"><table><thead><tr><th>操作</th>{Object.keys(table.data[0]).filter((field) => !(hiddenColumns[tableEntity] || []).includes(field)).map((field) => <th key={field}>{field}</th>)}</tr></thead><tbody>{table.data.map((row, index) => <tr key={index}><td><button onClick={() => setSelected({ id: `${tableEntity}:${row[table.primary_key]}`, data: { kind: 'record', entity: tableEntity, source_id: row[table.primary_key], displayName: String(row[table.display_column] ?? row[table.primary_key]), properties: row, editable_fields: table.editable_fields, sourceName: metadata[tableEntity]?.name } })}>檢視／編輯</button></td>{Object.keys(table.data[0]).filter((field) => !(hiddenColumns[tableEntity] || []).includes(field)).map((field) => <td key={field}>{row[field] == null ? '—' : typeof row[field] === 'object' ? JSON.stringify(row[field]) : String(row[field])}</td>)}</tr>)}</tbody></table></div></>}
    </section>}
  </div>;
}
export default memo(LazyProjectedGraph);
