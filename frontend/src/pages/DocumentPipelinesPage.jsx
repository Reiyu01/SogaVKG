import { useState } from 'react';
import { Background, Controls, ReactFlow, useEdgesState, useNodesState } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { useParams } from 'react-router-dom';
import { request, useResource, useUnsavedChanges } from '../api';
import { Badge, Empty, Notice, PageHeader } from '../ui';

const stages = [
  ['source', '文件來源', '接收 PDF、DOCX、TXT 等文件'],
  ['parse', '文字解析', '讀取正文並保留來源檔名'],
  ['chunk', '內容切分', '將文件分成模型可處理的段落'],
  ['extract', '欄位抽取', '依你設定的資料類型與欄位擷取'],
  ['align', '概念對齊', '將抽取到的名稱比對既有資料類型'],
  ['review', '人工審核', '校對候選資料並決定是否採用'],
];
const EMPTY_PIPELINES = [];
const newId = () => globalThis.crypto?.randomUUID?.() || `pipeline-${Date.now()}-${Math.random().toString(36).slice(2, 12)}`;
const makeDefinition = () => ({ id: newId(), nodes: stages.map(([type, title], index) => ({ id: `${type}-1`, type, position: { x: index * 210, y: 120 }, data: { label: title, config: type === 'extract' ? { entity: 'DocumentRecord', fields: ['title', 'summary', 'mentioned_entities'] } : type === 'chunk' ? { chunk_size: 2400 } : type === 'align' ? { enabled: false, normalization: 'trim_casefold', relation_name: 'related_to' } : {} } })), edges: stages.slice(1).map(([type], index) => ({ id: `edge-${index}`, source: `${stages[index][0]}-1`, target: `${type}-1`, animated: false })) });
const nodeStyle = { padding: 14, border: '1px solid var(--border-strong)', borderRadius: 10, background: 'var(--surface)', color: 'var(--text-strong)', fontWeight: 650, minWidth: 150, textAlign: 'center', boxShadow: '0 4px 12px #16335312' };

function newPipeline(name = '文件擷取流程') { return { id: newId(), name, definition: makeDefinition() }; }

function PipelineRunHistory({ projectId, pipelineId, onSelect }) {
  const resource = useResource(`/builder/projects/${projectId}/pipelines/${pipelineId}/runs`);
  return <section className="card"><h3>執行紀錄</h3><Notice error={resource.error} onRetry={resource.reload} />{resource.loading ? <p className="muted">載入執行紀錄…</p> : !resource.error && !resource.data?.runs?.length ? <p className="muted">尚無執行紀錄。</p> : resource.data?.runs?.length > 0 && <div className="table-scroll"><table><thead><tr><th>時間</th><th>文件</th><th>狀態</th><th>候選資料</th><th>操作</th></tr></thead><tbody>{resource.data.runs.map((item) => <tr key={item.id}><td>{new Date(item.created_at).toLocaleString()}</td><td>{item.input.files.map((file) => file.name).join(', ')}</td><td>{item.status}</td><td>{item.record_count}</td><td><button onClick={() => onSelect(item)}>檢視</button></td></tr>)}</tbody></table></div>}</section>;
}

export default function DocumentPipelinesPage() {
  const { projectId } = useParams();
  const resource = useResource(`/builder/projects/${projectId}/pipelines`);
  const items = resource.data?.pipelines ?? EMPTY_PIPELINES;
  const [selectedId, setSelectedId] = useState('');
  const [draft, setDraft] = useState(null);
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [activeNode, setActiveNode] = useState(null);
  const [files, setFiles] = useState([]);
  const [run, setRun] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [historyRevision, setHistoryRevision] = useState(0);
  const pipeline = items.find((item) => item.id === selectedId);
  const liveDefinition = { nodes: nodes.map(({ style: _style, ...node }) => node), edges };
  const dirty = Boolean(draft && (!pipeline || draft.name !== pipeline.name || JSON.stringify({ ...draft.definition, ...liveDefinition }) !== JSON.stringify(pipeline.definition)));
  useUnsavedChanges(dirty);

  function canReplaceDraft() { return !dirty || window.dispatchEvent(new Event('before-project-switch', { cancelable: true })); }

  function loadPipeline(item) {
    if (item.id !== selectedId && !canReplaceDraft()) return;
    setSelectedId(item.id); setDraft({ id: item.id, name: item.name, definition: structuredClone(item.definition) });
    setNodes(item.definition.nodes.map((node) => ({ ...node, style: nodeStyle })));
    setEdges(item.definition.edges); setActiveNode(null); setRun(null); setError('');
  }
  function createDraft() {
    if (draft && !canReplaceDraft()) return;
    try {
      const item = newPipeline(); setSelectedId(item.id); setDraft(item);
      setNodes(item.definition.nodes.map((node) => ({ ...node, style: nodeStyle })));
      setEdges(item.definition.edges); setActiveNode(null); setRun(null); setError(''); setNotice('已建立新流程草稿，設定步驟後請先儲存。');
    } catch (e) { setError(`建立流程失敗：${e.message}`); }
  }
  function updateNodeConfig(id, patch) {
    const updated = nodes.map((node) => node.id === id ? { ...node, data: { ...node.data, config: { ...node.data.config, ...patch } } } : node);
    setNodes(updated); setDraft((current) => ({ ...current, definition: { ...current.definition, nodes: updated.map(({ style: _style, ...node }) => node) } }));
    setActiveNode(updated.find((node) => node.id === id));
  }
  async function save() {
    if (busy || !draft) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const definition = { ...draft.definition, id: draft.id, nodes: nodes.map(({ style: _style, ...node }) => node), edges };
      const saved = await request(`/builder/projects/${projectId}/pipelines`, { method: 'POST', body: JSON.stringify({ name: draft.name, definition }) });
      setDraft({ id: saved.id, name: saved.name, definition: saved.definition }); setSelectedId(saved.id); resource.reload();
      setNotice('流程已儲存。你可以上傳文件執行，抽取結果會先進入審核。');
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function runPipeline() {
    if (busy || !draft || !pipeline || !files.length) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const payload = await Promise.all(files.map(async (file) => {
        if (file.size > 8 * 1024 * 1024) throw new Error(`${file.name} 超過 8 MB 上限。`);
        const bytes = new Uint8Array(await file.arrayBuffer());
        let binary = ''; for (let index = 0; index < bytes.length; index += 0x8000) binary += String.fromCharCode(...bytes.subarray(index, index + 0x8000));
        return { name: file.name, content_base64: btoa(binary) };
      }));
      const result = await request(`/builder/projects/${projectId}/pipelines/${pipeline.id}/run`, { method: 'POST', body: JSON.stringify({ files: payload }) });
      setRun(result); setNotice(`流程完成，產生 ${result.output.records.length} 筆候選資料，等待審核。`);
    } catch (e) { setError(e.message); } finally { setBusy(false); setHistoryRevision((value) => value + 1); }
  }
  async function saveReview() {
    if (!run || busy) return;
    setBusy(true); setError('');
    try {
      const reviewed = await request(`/builder/projects/${projectId}/pipelines/${pipeline.id}/runs/${run.id}/review`, { method: 'POST', body: JSON.stringify({ records: run.output.records }) });
      setRun(reviewed); setNotice('審核決定已儲存。');
    } catch (e) { setError(e.message); } finally { setBusy(false); setHistoryRevision((value) => value + 1); }
  }
  async function publish() {
    if (!run || busy) return;
    setBusy(true); setError('');
    try {
      const result = await request(`/builder/projects/${projectId}/pipelines/${pipeline.id}/runs/${run.id}/publish`, { method: 'POST' });
      setNotice(`已將 ${result.records} 筆審核資料加入「${result.entity}」。可到資料模型設定關係，再前往圖譜與 AI 查詢。`);
      setRun({ ...run, status: 'published', output: { ...run.output, published_entity: result.entity } });
      window.dispatchEvent(new Event('project-updated'));
    } catch (e) { setError(e.message); } finally { setBusy(false); setHistoryRevision((value) => value + 1); }
  }
  const selectedNode = activeNode && nodes.find((node) => node.id === activeNode.id);
  const config = selectedNode?.data?.config || {};
  const editingAlignment = selectedNode?.type === 'align' && config.enabled;
  const project = encodeURIComponent(projectId);
  const mappingsResource = useResource(editingAlignment
    ? `/builder/projects/${project}/mapping-options` : null, { timeoutMs: 45000 });
  const target = useResource(editingAlignment && config.target_entity
    ? `/builder/mapping/${encodeURIComponent(config.target_entity)}?project_id=${project}` : null, { timeoutMs: 20000 });
  const loadError = resource.error || mappingsResource.error || target.error;

  return <div className="page pipeline-page">
    <PageHeader title="文件處理流程" description="用流程圖定義文件如何解析與抽取。每次執行都保留候選結果，經人工審核後才加入專案資料模型。" actions={<button className="primary" onClick={createDraft}>新增流程</button>} />
    <Notice error={error || loadError} onRetry={loadError ? () => { resource.reload(); mappingsResource.reload(); target.reload(); } : undefined}>{notice}</Notice>
    <div className="pipeline-layout">
      <aside className="card pipeline-list"><h3>專案流程</h3>{resource.loading && <p className="muted">載入流程…</p>}{!resource.loading && !resource.error && !items.length && <p className="muted">尚未建立流程</p>}{items.map((item) => <button key={item.id} className={selectedId === item.id ? 'pipeline-list-active' : ''} onClick={() => loadPipeline(item)}><strong>{item.name}</strong><small>{item.definition.nodes.length} 個步驟</small></button>)}</aside>
      <section className="pipeline-main">
        {!draft ? <Empty title="建立文件處理流程">建立一條流程，將文件內容轉成可審核的候選資料。</Empty> : <>
          <div className="card pipeline-toolbar"><label>流程名稱<input value={draft.name} maxLength={120} onChange={(event) => setDraft({ ...draft, name: event.target.value })} /></label><button className="primary" disabled={busy} onClick={save}>{busy ? '處理中…' : '儲存流程'}</button></div>
          <div className="card pipeline-canvas"><ReactFlow nodes={nodes} edges={edges} onNodesChange={onNodesChange} onEdgesChange={onEdgesChange} onNodeClick={(_, node) => { setActiveNode(node); }} fitView fitViewOptions={{ padding: 0.25, maxZoom: 1 }} nodesConnectable={false}><Background color="#cbd6e3" gap={18} /><Controls /></ReactFlow></div>
          {selectedNode && <section className="card pipeline-config"><div className="row-between"><h3>{selectedNode.data.label}設定</h3><button onClick={() => setActiveNode(null)}>關閉</button></div>{selectedNode.type === 'extract' ? <div className="form-grid"><label>輸出資料類型<input value={config.entity || ''} onChange={(event) => updateNodeConfig(selectedNode.id, { entity: event.target.value })} placeholder="例如 DocumentRecord" /><small>使用英文字母、數字與底線，不能與既有類型重名。</small></label><label>抽取欄位<input value={(config.fields || []).join(', ')} onChange={(event) => updateNodeConfig(selectedNode.id, { fields: event.target.value.split(',').map((name) => name.trim()).filter(Boolean) })} placeholder="title, summary, mentioned_entities" /><small>以逗號分隔；例如 title, summary, event_date。</small></label></div> : selectedNode.type === 'align' ? <><label className="review-approval"><input type="checkbox" checked={Boolean(config.enabled)} onChange={(event) => updateNodeConfig(selectedNode.id, { enabled: event.target.checked })} />比對既有資料類型並建立圖譜關聯</label>{config.enabled && <div className="form-grid"><label>文件抽取欄位<select value={config.source_field || ''} onChange={(event) => updateNodeConfig(selectedNode.id, { source_field: event.target.value })}><option value="">選擇欄位</option>{nodes.find((node) => node.type === 'extract')?.data.config.fields?.map((field) => <option key={field}>{field}</option>)}</select></label><label>既有資料類型<select value={config.target_entity || ''} onChange={(event) => updateNodeConfig(selectedNode.id, { target_entity: event.target.value, target_field: '' })}><option value="">選擇資料類型</option>{mappingsResource.data?.mappings?.map((mapping) => <option key={mapping.entity}>{mapping.entity}</option>)}</select></label><label>比對欄位<select value={config.target_field || ''} onChange={(event) => updateNodeConfig(selectedNode.id, { target_field: event.target.value })}><option value="">選擇欄位</option>{(() => { const mapping = target.data; return [...new Set([mapping?.ingestion?.primary_key, ...Object.keys(mapping?.properties || {})].filter(Boolean))].map((field) => <option key={field}>{field}</option>); })()}</select></label><label>關係名稱<input value={config.relation_name || ''} onChange={(event) => updateNodeConfig(selectedNode.id, { relation_name: event.target.value })} placeholder="related_to" /></label><label>文字比對方式<select value={config.normalization || 'trim_casefold'} onChange={(event) => updateNodeConfig(selectedNode.id, { normalization: event.target.value })}><option value="exact">完全一致</option><option value="trim">忽略前後空白</option><option value="trim_casefold">忽略空白與大小寫</option></select></label></div>}</> : selectedNode.type === 'chunk' ? <label>每段文字字數<input type="number" min="500" max="8000" step="100" value={config.chunk_size || 2400} onChange={(event) => updateNodeConfig(selectedNode.id, { chunk_size: Number(event.target.value) })} /></label> : <p className="muted">{stages.find(([type]) => type === selectedNode.type)?.[2]}</p>}</section>}
          <section className="card pipeline-run"><h3>執行流程</h3><p className="muted">支援 TXT、Markdown、CSV、HTML、DOCX 與 PDF；單檔上限 8 MB，每次最多 10 個檔案。需要設定模型服務後才能抽取。</p><div className="actions"><input aria-label="選擇文件" type="file" multiple accept=".txt,.md,.csv,.html,.htm,.docx,.pdf" onChange={(event) => setFiles([...event.target.files || []])} /><button className="primary" disabled={busy || !pipeline || !files.length} onClick={runPipeline}>{busy ? '流程執行中…' : '執行並預覽抽取'}</button></div>{files.length > 0 && <p className="muted">已選擇 {files.length} 個文件</p>}</section>
          {pipeline && <PipelineRunHistory key={`${pipeline.id}-${historyRevision}`} projectId={projectId} pipelineId={pipeline.id} onSelect={async (item) => { try { setRun(await request(`/builder/projects/${projectId}/pipelines/${pipeline.id}/runs/${item.id}`)); } catch (e) { setError(e.message); } }} />}
          {run && <section className="card pipeline-review"><div className="row-between"><div><h3>抽取結果審核</h3><p className="muted">逐筆檢查模型抽取內容。未勾選的候選資料不會發布。</p>{run.output.alignment && <small>概念對齊：成功 {run.output.alignment.matched} 筆、未匹配 {run.output.alignment.unmatched} 筆、重複歧義 {run.output.alignment.ambiguous} 筆</small>}</div><Badge tone={run.status === 'published' ? 'good' : 'warning'}>{run.status === 'published' ? '已加入模型' : `${run.output.records.length} 筆待審核`}</Badge></div>
            {!run.output.records.length ? <p className="muted">沒有抽取到候選資料，請檢查文件文字或欄位設定。</p> : <div className="review-records">{run.output.records.map((record, index) => <article key={`${record.document_name}-${record.chunk_index}-${index}`} className="review-record"><label className="review-approval"><input type="checkbox" checked={Boolean(record.approved)} disabled={run.status === 'published'} onChange={(event) => setRun({ ...run, status: 'awaiting_review', output: { ...run.output, records: run.output.records.map((item, row) => row === index ? { ...item, approved: event.target.checked } : item) } })} />採用</label>{run.output.alignment && <p className="muted">對齊狀態：{record.alignment_status === 'matched' ? `已匹配「${record.alignment_target_value}」` : record.alignment_status === 'ambiguous' ? '多筆符合，需人工判斷' : '沒有符合的既有資料'}</p>}<div className="form-grid">{run.output.field_names.map((field) => <label key={field}>{field}<textarea rows={2} value={record[field] == null ? '' : String(record[field])} disabled={run.status === 'published'} onChange={(event) => setRun({ ...run, status: 'awaiting_review', output: { ...run.output, records: run.output.records.map((item, row) => row === index ? { ...item, [field]: event.target.value } : item) } })} /></label>)}</div><details><summary>來源證據：{record.document_name} · 段落 {record.chunk_index}</summary><p>{record.source_excerpt}</p></details></article>)}</div>}
            <div className="actions" style={{ marginTop: 18 }}><button disabled={busy || !['awaiting_review', 'reviewed'].includes(run.status)} onClick={saveReview}>儲存審核</button><button className="primary" disabled={busy || run.status !== 'reviewed'} onClick={publish}>發布已採用資料</button></div>
          </section>}
        </>}
      </section>
    </div>
  </div>;
}
