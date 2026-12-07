import { useEffect, useMemo, useState } from 'react';
import { addEdge, Background, Controls, Handle, MiniMap, Position, ReactFlow, useEdgesState, useNodesState } from '@xyflow/react';
import '@xyflow/react/dist/style.css';
import { request, useResource, useUnsavedChanges } from '../api';
import { Empty, Notice, Loading } from '../ui';
import { confirmDialog } from '../feedback';

const catalog = [
  { category: '觸發條件', nodes: [
    ['manual_trigger', '手動觸發', '手動啟動測試或執行流程'],
    ['schedule_trigger', '排程觸發', '依時區與頻率定期啟動'],
    ['webhook_trigger', 'Webhook 觸發', '由外部服務呼叫專屬入口'],
    ['data_change_trigger', '資料異動觸發', '資料同步或更新後啟動'],
  ] },
  { category: '圖譜資料', nodes: [
    ['entity_query', '查詢圖譜資料', '從專案已建置的圖譜讀取資料'],
    ['relation', '展開資料關係', '沿 Mapping 關係讀取關聯資料'],
    ['filter', '篩選資料', '依欄位條件縮小資料集合'],
  ] },
  { category: '資料處理', nodes: [
    ['select_fields', '選取欄位', '保留流程需要的欄位'],
    ['transform_field', '欄位轉換', '清理或轉換文字與數字格式'],
    ['calculate_field', '計算欄位', '由既有欄位計算新值'],
    ['aggregate', '分組與彙總', '依欄位分組並計算統計值'],
    ['sort_limit', '排序與取前幾筆', '排序資料並限制輸出筆數'],
    ['deduplicate', '去重', '依欄位移除重複資料'],
    ['batch', '批次處理', '將資料分成指定大小的批次'],
    ['validate_rows', '資料檢查與分流', '依必填欄位分成有效與需修正資料'],
  ] },
  { category: '流程控制', nodes: [
    ['condition', '條件分流', '符合與不符合條件走不同分支'],
    ['merge', '合併分支', '將多個流程分支合併'],
    ['delay', '等待', '等待指定時間後繼續流程'],
    ['approval', '人工確認', '等待使用者核准或退回'],
  ] },
  { category: 'Google API', nodes: [
    ['gmail_send', 'Gmail 寄信', '使用已授權帳號寄送郵件'],
    ['google_sheets_read', '讀取 Google Sheets', '讀取已授權的試算表資料'],
    ['google_calendar_event', '建立 Google 日曆事件', '新增行事曆事件'],
  ] },
  { category: '動作', nodes: [
    ['notification', '建立站內提醒', '在平台建立可追溯的提醒'],
    ['webhook_action', '呼叫 Webhook', '傳送欄位至已設定的外部服務'],
  ] },
];
const labels = Object.fromEntries(catalog.flatMap((group) => group.nodes.map(([type, label]) => [type, label])));
const id = () => globalThis.crypto?.randomUUID?.() || `flow-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;

function FlowNode({ data, selected }) {
  const condition = data.nodeType === 'condition';
  const validation = data.nodeType === 'validate_rows';
  return <div className={`flow-node ${selected ? 'selected' : ''}`}>
    <Handle type="target" position={Position.Top} id="input" />
    <span className="flow-node-kind">{catalog.find((group) => group.nodes.some(([type]) => type === data.nodeType))?.category || 'Flow'}</span>
    <strong>{data.label}</strong>
    {condition || validation ? <div className="flow-node-branches"><span>{validation ? '有效' : '符合'}</span><span>{validation ? '需修正' : '不符合'}</span></div> : null}
    {condition ? <><Handle type="source" position={Position.Bottom} id="true" style={{ left: '30%' }} /><Handle type="source" position={Position.Bottom} id="false" style={{ left: '70%' }} /></> : validation ? <><Handle type="source" position={Position.Bottom} id="valid" style={{ left: '30%' }} /><Handle type="source" position={Position.Bottom} id="invalid" style={{ left: '70%' }} /></> : <Handle type="source" position={Position.Bottom} id="output" />}
  </div>;
}
const nodeTypes = { flowNode: FlowNode };

function cleanNode(node) {
  const { style: _style, ...saved } = node;
  return saved;
}

export default function AutomationFlowsPage() {
  const projectsResource = useResource('/builder/projects');
  const [projectId, setProjectId] = useState(() => new URLSearchParams(window.location.search).get('project_id') || '');
  const [selectedId, setSelectedId] = useState('');
  const [draft, setDraft] = useState(null);
  const [nodes, setNodes, onNodesChange] = useNodesState([]);
  const [edges, setEdges, onEdgesChange] = useEdgesState([]);
  const [flowInstance, setFlowInstance] = useState(null);
  const [activeNodeId, setActiveNodeId] = useState('');
  const [panel, setPanel] = useState('');
  const [contextMenu, setContextMenu] = useState(null);
  const [search, setSearch] = useState('');
  const [expandedCategory, setExpandedCategory] = useState('觸發條件');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [validation, setValidation] = useState(null);
  const [dirty, setDirty] = useState(false);
  const [run, setRun] = useState(null);
  const [runRevision, setRunRevision] = useState(0);
  const [googleConnectors, setGoogleConnectors] = useState(['gmail']);
  const flowsPath = projectId ? `/builder/projects/${encodeURIComponent(projectId)}/automation-flows` : '';
  const mappingsPath = projectId ? `/builder/mappings?project_id=${encodeURIComponent(projectId)}` : '';
  const flowsResource = useResource(flowsPath);
  const mappingsResource = useResource(mappingsPath);
  const runsResource = useResource(projectId && selectedId ? `/builder/projects/${encodeURIComponent(projectId)}/automation-flows/${encodeURIComponent(selectedId)}/runs` : '');
  const approvalsResource = useResource(projectId ? `/builder/projects/${encodeURIComponent(projectId)}/automation-flows/approvals` : '');
  const googleResource = useResource(projectId ? `/builder/projects/${encodeURIComponent(projectId)}/automation-flows/google/connection` : '');
  const flows = flowsResource.data?.flows || [];
  const currentProject = projectsResource.data?.projects?.find((project) => project.id === projectId);
  const resourceError = projectsResource.error || (projectId && (flowsResource.error || mappingsResource.error || googleResource.error || approvalsResource.error || (selectedId && runsResource.error)));
  const activeNode = nodes.find((node) => node.id === activeNodeId);
  const nodeConfig = activeNode?.data?.config || {};
  const chosenEntityId = nodeConfig.entity_id || nodeConfig.entity || '';
  const chosenMapping = useMemo(() => mappingsResource.data?.mappings?.find((mapping) => mapping.entity === chosenEntityId), [mappingsResource.data, chosenEntityId]);
  const filteredCatalog = catalog.map((group) => ({ ...group, nodes: group.nodes.filter((item) => !search || `${item[1]} ${item[2]} ${group.category}`.toLowerCase().includes(search.toLowerCase())) })).filter((group) => group.nodes.length);
  useUnsavedChanges(dirty);

  useEffect(() => {
    if (projectId && projectsResource.data && !projectsResource.data.projects.some((project) => project.id === projectId)) setProjectId('');
  }, [projectId, projectsResource.data]);

  useEffect(() => {
    const result = new URLSearchParams(window.location.search).get('google');
    if (result) {
      setNotice(result === 'connected' ? 'Google 帳號已連結。' : result === 'denied' ? 'Google 授權未完成。' : 'Google 帳號連結失敗，請確認 OAuth 設定後重試。');
      googleResource.reload();
      window.history.replaceState({}, '', `${window.location.pathname}?project_id=${encodeURIComponent(projectId)}`);
    }
  }, [projectId]);

  function setDefinition(nextNodes, nextEdges = edges) {
    if (!draft) return;
    setDraft((current) => ({ ...current, definition: { ...current.definition, nodes: nextNodes.map(cleanNode), edges: nextEdges } }));
    setValidation(null);
    setDirty(true);
  }
  async function loadFlow(flow) {
    if (dirty && !(await confirmDialog({ title: '捨棄尚未儲存的修改？', message: '切換到其他 Flow 後，這次的修改會遺失。', confirmLabel: '捨棄並切換', danger: true }))) return;
    setSelectedId(flow.id); setDraft(structuredClone(flow));
    setNodes((flow.definition.nodes || []).map((node) => ({ ...node, type: 'flowNode', style: undefined })));
    setEdges(flow.definition.edges || []); setActiveNodeId(''); setPanel(''); setValidation(null); setError(''); setNotice(''); setRun(null); setDirty(false);
  }
  async function createFlow() {
    if (dirty && !(await confirmDialog({ title: '捨棄尚未儲存的修改？', message: '建立新 Flow 後，這次的修改會遺失。', confirmLabel: '捨棄並建立', danger: true }))) return;
    const flowId = id();
    const flow = { id: flowId, name: '未命名 Flow', definition: { id: flowId, nodes: [], edges: [] } };
    setSelectedId(flowId); setDraft(flow); setNodes([]); setEdges([]); setActiveNodeId(''); setPanel(''); setValidation(null); setNotice('空白 Flow 已建立。右鍵畫布或按「新增節點」開始設計。'); setError(''); setRun(null); setDirty(true);
  }
  function insertNode(type, position, isFlowPosition = false) {
    const flowPosition = isFlowPosition ? position : flowInstance?.screenToFlowPosition(position || { x: window.innerWidth / 2, y: window.innerHeight / 2 }) || { x: 260, y: 180 };
    const label = labels[type] || type;
    const node = { id: id(), type: 'flowNode', position: flowPosition, data: { label, nodeType: type, config: {} } };
    const nextNodes = [...nodes, node];
    setNodes(nextNodes); setDefinition(nextNodes); setActiveNodeId(node.id); setPanel('settings'); setContextMenu(null);
  }
  function updateNode(patch) {
    if (!activeNode) return;
    const nextNodes = nodes.map((node) => node.id === activeNode.id ? { ...node, data: { ...node.data, ...patch, config: { ...node.data.config, ...(patch.config || {}) } } } : node);
    setNodes(nextNodes); setDefinition(nextNodes);
  }
  function removeActiveNode() {
    const nextNodes = nodes.filter((node) => node.id !== activeNodeId);
    const nextEdges = edges.filter((edge) => edge.source !== activeNodeId && edge.target !== activeNodeId);
    setNodes(nextNodes); setEdges(nextEdges); setDefinition(nextNodes, nextEdges); setActiveNodeId(''); setPanel('');
  }
  function onDrop(event) {
    event.preventDefault();
    const type = event.dataTransfer.getData('application/sogavkg-flow-node');
    if (type) insertNode(type, { x: event.clientX, y: event.clientY });
  }
  async function validate() {
    if (!draft || !projectId) return;
    setBusy(true); setError('');
    try {
      setValidation(await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/validate`, { method: 'POST', body: JSON.stringify({ name: draft.name, definition: { ...draft.definition, nodes: nodes.map(cleanNode), edges } }) }));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function save() {
    if (!draft || !projectId || busy) return;
    setBusy(true); setError(''); setNotice('');
    try {
      const definition = { ...draft.definition, id: draft.id, nodes: nodes.map(cleanNode), edges };
      const saved = await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows`, { method: 'POST', body: JSON.stringify({ name: draft.name, definition }) });
      setDraft(saved); setSelectedId(saved.id); setDirty(false); flowsResource.reload(); setNotice('Flow 草稿已儲存。尚未啟用任何排程、API 或資料異動。');
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function runFlow() {
    if (!draft || !selectedId || dirty || busy) return;
    const externalActions = nodes.filter((node) => ['gmail_send', 'google_calendar_event', 'webhook_action'].includes(node.data.nodeType));
    if (externalActions.length && !(await confirmDialog({ title: '這個 Flow 會執行外部動作', message: '繼續後會實際寄送郵件、建立日曆事件或呼叫 Webhook。', confirmLabel: '執行 Flow', danger: true }))) return;
    setBusy(true); setError(''); setNotice(''); setRun(null);
    try {
      const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/${encodeURIComponent(selectedId)}/run`, { method: 'POST', body: JSON.stringify({ input: {} }) });
      setRun(result); setNotice('Flow 執行完成。'); setRunRevision((value) => value + 1); runsResource.reload(); window.dispatchEvent(new Event('sogavkg-notifications-updated'));
    } catch (e) { setError(e.message); runsResource.reload(); }
    finally { setBusy(false); }
  }
  async function decideApproval(approvalId, approved) {
    try {
      await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/approvals/${encodeURIComponent(approvalId)}/decision`, { method: 'POST', body: JSON.stringify({ approved }) });
      approvalsResource.reload(); runsResource.reload(); setNotice(approved ? '已核准並繼續執行 Flow。' : '已拒絕此 Flow 執行。');
    } catch (e) { setError(e.message); }
  }
  async function connectGoogle() {
    if (!projectId || !googleConnectors.length) return;
    setBusy(true); setError('');
    try {
      const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/google/authorize`, { method: 'POST', body: JSON.stringify({ connectors: googleConnectors }) });
      window.location.assign(result.authorization_url);
    } catch (e) { setError(e.message); setBusy(false); }
  }
  async function disconnectGoogle() {
    try {
      await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/google/connection`, { method: 'DELETE' });
      googleResource.reload(); setNotice('Google 帳號已從此專案解除連結。');
    } catch (e) { setError(e.message); }
  }
  async function toggleFlowEnabled() {
    const saved = flows.find((flow) => flow.id === selectedId);
    if (!saved || dirty || busy) return;
    if (!saved.enabled && saved.definition.nodes.some((node) => ['gmail_send', 'google_calendar_event', 'webhook_action'].includes(node.data.nodeType)) && !(await confirmDialog({ title: '啟用這個 Flow？', message: '啟用後，排程或資料異動可能會自動寄送郵件、建立日曆事件或呼叫 Webhook。', confirmLabel: '啟用 Flow' }))) return;
    setBusy(true); setError('');
    try {
      await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/${encodeURIComponent(selectedId)}/enabled`, { method: 'POST', body: JSON.stringify({ enabled: !saved.enabled }) });
      flowsResource.reload();
      setNotice(saved.enabled ? 'Flow 已停用。' : 'Flow 已啟用；排程由 automation worker 執行。');
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  async function revealWebhookToken() {
    try {
      const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/automation-flows/${encodeURIComponent(selectedId)}/webhook-token`, { method: 'POST' });
      setNotice(`Webhook URL：${result.url}\n${result.header.replace('<token>', result.token)}\n此 Token 僅顯示一次，請妥善保存。`);
    } catch (e) { setError(e.message); }
  }
  function canvasContextMenu(event) {
    event.preventDefault();
    setContextMenu({ x: event.clientX, y: event.clientY });
    setPanel('');
  }
  function addFromContextMenu() {
    if (!contextMenu) return;
    setPanel('catalog');
    setAddPosition(flowInstance?.screenToFlowPosition({ x: contextMenu.x, y: contextMenu.y }) || { x: 260, y: 180 });
    setContextMenu(null);
  }
  const [addPosition, setAddPosition] = useState(null);
  const selectedProjectOptions = projectsResource.data?.projects || [];
  const mappedFieldOptions = chosenMapping ? [...new Set([chosenMapping.ingestion?.primary_key, ...Object.keys(chosenMapping.properties || {})].filter(Boolean))] : [];

  return <main className="automation-shell">
    <header className="automation-header">
      <div className="automation-project-select"><span className="eyebrow">自動化 FLOW</span><select aria-label="選擇專案" value={projectId} onChange={async (event) => { const nextProject = event.target.value; if (dirty && !(await confirmDialog({ title: '捨棄尚未儲存的修改？', message: '切換專案後，這個 Flow 的修改會遺失。', confirmLabel: '捨棄並切換', danger: true }))) return; setProjectId(nextProject); setSelectedId(''); setDraft(null); setNodes([]); setEdges([]); setPanel(''); setDirty(false); }}><option value="">選擇專案</option>{selectedProjectOptions.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}</select></div>
      <div className="automation-heading"><strong>{currentProject?.name || '選擇專案'}</strong>{draft && <input aria-label="Flow 名稱" value={draft.name} onChange={(event) => { setDraft({ ...draft, name: event.target.value }); setDirty(true); }} />}</div>
      <div className="actions"><span className="automation-google-state">{googleResource.data?.connected ? `Google · ${googleResource.data.email}` : 'Google 未連結'}</span><button onClick={() => setPanel(panel === 'google' ? '' : 'google')} disabled={!projectId}>{googleResource.data?.connected ? 'Google 設定' : '連接 Google'}</button><button onClick={() => { if (!draft) createFlow(); setPanel('catalog'); setAddPosition(null); }} disabled={!projectId}>＋ 新增節點</button><button onClick={validate} disabled={!draft || busy}>驗證</button><button onClick={runFlow} disabled={!selectedId || dirty || busy}>{busy ? '執行中…' : '執行'}</button>{flows.some((flow) => flow.id === selectedId && flow.enabled) && nodes.some((node) => node.data.nodeType === 'webhook_trigger') && <button onClick={revealWebhookToken}>Webhook 設定</button>}{flows.some((flow) => flow.id === selectedId && nodes.some((node) => ['schedule_trigger', 'webhook_trigger', 'data_change_trigger'].includes(node.data.nodeType))) && <button disabled={dirty || busy} onClick={toggleFlowEnabled}>{flows.find((flow) => flow.id === selectedId)?.enabled ? '停用' : '啟用'}</button>}<button className="primary" onClick={save} disabled={!draft || busy}>儲存</button></div>
    </header>
    <Notice error={error || resourceError} onRetry={resourceError ? () => { projectsResource.reload(); flowsResource.reload(); mappingsResource.reload(); googleResource.reload(); approvalsResource.reload(); runsResource.reload(); } : undefined}>{notice}</Notice>
    {projectsResource.loading ? <Loading /> : !selectedProjectOptions.length ? <Empty title="沒有可用專案">建立專案或請管理者將你加入專案後，即可設計自動化 Flow。</Empty> : !projectId ? <Empty title="選擇專案">Flow 會在所選專案的權限範圍內讀取圖譜資料。</Empty> : <div className="automation-workspace">
      <aside className="automation-flow-list"><div className="automation-flow-list-head"><strong>Flows</strong><button title="新增 Flow" aria-label="新增 Flow" onClick={createFlow}>＋</button></div>{flowsResource.loading && <small>載入中…</small>}{!flowsResource.loading && !flowsResource.error && !flows.length && <small>尚未建立 Flow</small>}{flows.map((flow) => <button key={flow.id} className={selectedId === flow.id ? 'selected' : ''} onClick={() => loadFlow(flow)}><span>{flow.name}</span><small>{flow.enabled ? '● 已啟用' : '草稿'} · {flow.definition.nodes.length} 個節點</small></button>)}
        <div className="automation-history"><strong>最近執行</strong>{runsResource.data?.runs?.slice(0, 6).map((item) => <button key={item.id} onClick={() => { setRun(item); setRunRevision((value) => value + 1); }}><span>{item.status === 'completed' ? '完成' : item.status === 'failed' ? '失敗' : item.status}</span><small>{new Date(item.created_at).toLocaleString()}</small></button>)}</div>
        <div className="automation-history"><strong>待人工確認</strong>{approvalsResource.data?.approvals?.filter((item) => item.status === 'pending').slice(0, 8).map((item) => <article key={item.id}><span>{item.payload.records?.length || 0} 筆資料等待確認</span><div><button onClick={() => decideApproval(item.id, true)}>核准</button><button className="danger" onClick={() => decideApproval(item.id, false)}>拒絕</button></div></article>)}</div>
      </aside>
      <section className="automation-editor" onDrop={onDrop} onDragOver={(event) => event.preventDefault()}>
        {draft ? <>
          <div className="automation-canvas"><ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} onInit={setFlowInstance} onNodesChange={(changes) => { onNodesChange(changes); if (changes.some((change) => ['position', 'remove', 'add', 'replace'].includes(change.type))) setDirty(true); }} onEdgesChange={(changes) => { onEdgesChange(changes); if (changes.some((change) => ['remove', 'add', 'replace'].includes(change.type))) setDirty(true); }} onConnect={(connection) => { const nextEdges = addEdge(connection, edges); setEdges(nextEdges); setDefinition(nodes, nextEdges); }} onPaneClick={() => { setContextMenu(null); }} onPaneContextMenu={canvasContextMenu} onNodeClick={(_, node) => { setActiveNodeId(node.id); setPanel('settings'); setContextMenu(null); }} onDragOver={(event) => { event.preventDefault(); event.dataTransfer.dropEffect = 'move'; }} fitView fitViewOptions={{ padding: 0.2 }}><Background color="#cbd6e3" gap={20} /><MiniMap pannable zoomable /><Controls /></ReactFlow>
            {!nodes.length && <div className="automation-canvas-empty" aria-hidden="true"><strong>從空白畫布開始</strong><span>在畫布按右鍵新增節點，或從節點庫拖曳到這裡</span></div>}
          </div>
          {contextMenu && <div className="automation-context-menu" style={{ left: contextMenu.x, top: contextMenu.y }}><button onClick={addFromContextMenu}>＋ 加入節點</button><button onClick={() => setContextMenu(null)}>取消</button></div>}
          {panel && panel !== 'google' && <aside className="automation-side-panel">
            <div className="automation-side-panel-head"><strong>{panel === 'catalog' ? '節點庫' : activeNode?.data.label || '節點設定'}</strong><button aria-label="關閉側欄" onClick={() => setPanel('')}>×</button></div>
            {panel === 'catalog' ? <div className="automation-catalog"><input placeholder="搜尋節點" value={search} onChange={(event) => setSearch(event.target.value)} />{filteredCatalog.map((group) => <section key={group.category}><button className="automation-category" onClick={() => setExpandedCategory(expandedCategory === group.category ? '' : group.category)}><span>{expandedCategory === group.category ? '▾' : '▸'}　{group.category}</span><small>{group.nodes.length}</small></button>{expandedCategory === group.category && group.nodes.map(([type, label, description]) => <button key={type} className="automation-catalog-node" draggable onDragStart={(event) => event.dataTransfer.setData('application/sogavkg-flow-node', type)} onClick={() => insertNode(type, addPosition || undefined, Boolean(addPosition))}><strong>{label}</strong><small>{description}</small></button>)}</section>)}</div> : activeNode && <div className="automation-node-settings">
              <label>節點名稱<input value={activeNode.data.label || ''} onChange={(event) => updateNode({ label: event.target.value })} /></label>
              {['entity_query', 'relation', 'filter', 'data_change_trigger'].includes(activeNode.data.nodeType) && <>
                <label>圖譜資料類型<select value={chosenEntityId} onChange={(event) => updateNode({ config: { entity_id: event.target.value, entity: event.target.value, property_id: '' } })}><option value="">選擇資料類型</option>{mappingsResource.data?.mappings?.map((mapping) => <option key={mapping.entity} value={mapping.entity}>{mapping.label || mapping.entity}</option>)}</select><small>保存圖譜 Entity key；名稱只用於顯示。此清單限於目前專案可存取的 Mapping。</small></label>
                {activeNode.data.nodeType === 'relation' && <><label>Mapping Relation<select value={nodeConfig.relation_id || ''} onChange={(event) => { const relationId = event.target.value; const target = chosenMapping?.relations?.[relationId]?.target?.entity || ''; updateNode({ config: { relation_id: relationId, target_entity_id: target } }); }}><option value="">選擇已設定關係</option>{Object.entries(chosenMapping?.relations || {}).map(([relationId, relation]) => <option key={relationId} value={relationId}>{relation.label || relationId} → {relation.target?.entity || '未設定目標'}</option>)}</select></label>{nodeConfig.target_entity_id && <small>目標資料類型：{mappingsResource.data?.mappings?.find((item) => item.entity === nodeConfig.target_entity_id)?.label || nodeConfig.target_entity_id}</small>}</>}
                {activeNode.data.nodeType === 'filter' && <><label>欄位<select value={nodeConfig.property_id || ''} onChange={(event) => updateNode({ config: { property_id: event.target.value } })}><option value="">選擇欄位</option>{mappedFieldOptions.map((field) => <option key={field} value={field}>{field}</option>)}</select></label><label>運算子<select value={nodeConfig.operator || 'equals'} onChange={(event) => updateNode({ config: { operator: event.target.value } })}><option value="equals">等於</option><option value="contains">包含</option><option value="greater_than">大於</option><option value="less_than">小於</option><option value="is_empty">為空</option><option value="is_not_empty">不為空</option></select></label><label>比較值<input value={nodeConfig.value || ''} onChange={(event) => updateNode({ config: { value: event.target.value } })} /></label></>}
              </>}
              {activeNode.data.nodeType === 'select_fields' && <label>要保留的欄位<input value={Array.isArray(nodeConfig.fields) ? nodeConfig.fields.join(', ') : nodeConfig.fields || ''} onChange={(event) => updateNode({ config: { fields: event.target.value } })} placeholder="例如 name, status, priority" /><small>以逗號分隔；系統會保留圖譜記錄識別資訊供後續關聯使用。</small></label>}
              {activeNode.data.nodeType === 'transform_field' && <><label>來源欄位<input value={nodeConfig.field || ''} onChange={(event) => updateNode({ config: { field: event.target.value } })} placeholder="例如 name" /></label><label>轉換方式<select value={nodeConfig.operation || 'trim'} onChange={(event) => updateNode({ config: { operation: event.target.value } })}><option value="trim">移除前後空白</option><option value="lowercase">轉小寫</option><option value="uppercase">轉大寫</option><option value="to_text">轉文字</option><option value="to_number">轉數字</option><option value="empty_to_null">空字串轉空值</option></select></label><label>輸出欄位<input value={nodeConfig.output_field || ''} onChange={(event) => updateNode({ config: { output_field: event.target.value } })} placeholder="留空則覆寫來源欄位" /></label></>}
              {activeNode.data.nodeType === 'calculate_field' && <><label>欄位 A<input value={nodeConfig.field_a || ''} onChange={(event) => updateNode({ config: { field_a: event.target.value } })} /></label><label>計算方式<select value={nodeConfig.operation || 'add'} onChange={(event) => updateNode({ config: { operation: event.target.value } })}><option value="add">相加</option><option value="subtract">相減</option><option value="multiply">相乘</option><option value="divide">相除</option><option value="concat">文字串接</option></select></label><label>欄位 B<input value={nodeConfig.field_b || ''} onChange={(event) => updateNode({ config: { field_b: event.target.value } })} /></label><label>輸出欄位<input value={nodeConfig.output_field || ''} onChange={(event) => updateNode({ config: { output_field: event.target.value } })} placeholder="例如 total" /></label>{nodeConfig.operation === 'concat' && <label>串接符號<input value={nodeConfig.separator || ''} onChange={(event) => updateNode({ config: { separator: event.target.value } })} /></label>}</>}
              {activeNode.data.nodeType === 'aggregate' && <><label>分組欄位<input value={Array.isArray(nodeConfig.group_by) ? nodeConfig.group_by.join(', ') : nodeConfig.group_by || ''} onChange={(event) => updateNode({ config: { group_by: event.target.value } })} placeholder="例如 status, assigned_team" /></label><label>彙總方式<select value={nodeConfig.operation || 'count'} onChange={(event) => updateNode({ config: { operation: event.target.value } })}><option value="count">計算筆數</option><option value="sum">加總</option><option value="average">平均</option><option value="minimum">最小值</option><option value="maximum">最大值</option></select></label>{nodeConfig.operation && nodeConfig.operation !== 'count' && <label>數值欄位<input value={nodeConfig.field || ''} onChange={(event) => updateNode({ config: { field: event.target.value } })} /></label>}<label>結果欄位名稱<input value={nodeConfig.output_field || ''} onChange={(event) => updateNode({ config: { output_field: event.target.value } })} placeholder="例如 ticket_count" /></label></>}
              {activeNode.data.nodeType === 'sort_limit' && <><label>排序欄位<input value={nodeConfig.field || ''} onChange={(event) => updateNode({ config: { field: event.target.value } })} /></label><label>排序方向<select value={nodeConfig.direction || 'ascending'} onChange={(event) => updateNode({ config: { direction: event.target.value } })}><option value="ascending">由小到大／A 到 Z</option><option value="descending">由大到小／Z 到 A</option></select></label><label>最多輸出筆數<input type="number" min="1" max="500" value={nodeConfig.limit || 20} onChange={(event) => updateNode({ config: { limit: Number(event.target.value) } })} /></label></>}
              {activeNode.data.nodeType === 'deduplicate' && <label>判斷重複的欄位<input value={Array.isArray(nodeConfig.fields) ? nodeConfig.fields.join(', ') : nodeConfig.fields || ''} onChange={(event) => updateNode({ config: { fields: event.target.value } })} placeholder="留空則比較整筆公開資料；可填多欄" /></label>}
              {activeNode.data.nodeType === 'batch' && <label>每批筆數<input type="number" min="1" max="500" value={nodeConfig.batch_size || 50} onChange={(event) => updateNode({ config: { batch_size: Number(event.target.value) } })} /><small>此節點會依批次大小分段處理並合併輸出；目前流程結果仍受 500 筆上限限制。</small></label>}
              {activeNode.data.nodeType === 'validate_rows' && <label>必填欄位<input value={Array.isArray(nodeConfig.required_fields) ? nodeConfig.required_fields.join(', ') : nodeConfig.required_fields || ''} onChange={(event) => updateNode({ config: { required_fields: event.target.value } })} placeholder="例如 asset_code, status" /><small>以逗號分隔；從「有效」或「需修正」端口接出分支。</small></label>}
              {activeNode.data.nodeType === 'condition' && <><label>資料類型<select value={nodeConfig.entity_id || ''} onChange={(event) => updateNode({ config: { entity_id: event.target.value, field: '' } })}><option value="">選擇資料類型</option>{mappingsResource.data?.mappings?.map((mapping) => <option key={mapping.entity} value={mapping.entity}>{mapping.label || mapping.entity}</option>)}</select></label><label>欄位<select value={nodeConfig.field || ''} onChange={(event) => updateNode({ config: { field: event.target.value } })}><option value="">選擇欄位</option>{(() => { const mapping = mappingsResource.data?.mappings?.find((item) => item.entity === nodeConfig.entity_id); return [...new Set([mapping?.ingestion?.primary_key, ...Object.keys(mapping?.properties || {})].filter(Boolean))].map((field) => <option key={field} value={field}>{field}</option>); })()}</select></label><label>運算子<select value={nodeConfig.operator || 'equals'} onChange={(event) => updateNode({ config: { operator: event.target.value } })}><option value="equals">等於</option><option value="not_equals">不等於</option><option value="contains">包含</option><option value="greater_than">大於</option><option value="less_than">小於</option><option value="is_empty">為空</option><option value="is_not_empty">不為空</option></select></label><label>比較值<input value={nodeConfig.value || ''} onChange={(event) => updateNode({ config: { value: event.target.value } })} /></label></>}
              {['notification', 'gmail_send'].includes(activeNode.data.nodeType) && <><label>{activeNode.data.nodeType === 'gmail_send' ? '收件人' : '提醒標題'}<input value={activeNode.data.nodeType === 'gmail_send' ? nodeConfig.to || '' : nodeConfig.subject || ''} onChange={(event) => updateNode({ config: activeNode.data.nodeType === 'gmail_send' ? { to: event.target.value } : { subject: event.target.value } })} /></label><label>{activeNode.data.nodeType === 'gmail_send' ? '郵件主旨' : '提醒內容'}<textarea value={activeNode.data.nodeType === 'gmail_send' ? nodeConfig.subject || '' : nodeConfig.message || ''} onChange={(event) => updateNode({ config: activeNode.data.nodeType === 'gmail_send' ? { subject: event.target.value } : { message: event.target.value } })} /></label>{activeNode.data.nodeType === 'gmail_send' && <label>郵件內容<textarea value={nodeConfig.body || ''} onChange={(event) => updateNode({ config: { body: event.target.value } })} /></label>}</>}
              {activeNode.data.nodeType === 'schedule_trigger' && <><label>每隔幾分鐘執行<input type="number" min="1" max="10080" value={nodeConfig.interval_minutes || 60} onChange={(event) => updateNode({ config: { interval_minutes: Number(event.target.value) } })} /></label><small>需啟動 SogaVKG automation worker。</small></>}
              {activeNode.data.nodeType === 'data_change_trigger' && <><label>每隔幾分鐘檢查<input type="number" min="1" max="10080" value={nodeConfig.interval_minutes || 60} onChange={(event) => updateNode({ config: { interval_minutes: Number(event.target.value) } })} /></label><small>監控新增或修改的紀錄；第一次啟用只建立基準，不會把既有資料當成異動。</small></>}
              {activeNode.data.nodeType === 'google_sheets_read' && <><label>試算表 ID<input value={nodeConfig.spreadsheet_id || ''} onChange={(event) => updateNode({ config: { spreadsheet_id: event.target.value } })} /></label><label>工作表範圍<input value={nodeConfig.range || ''} onChange={(event) => updateNode({ config: { range: event.target.value } })} placeholder="例如 Sheet1!A1:F100" /></label></>}
              {activeNode.data.nodeType === 'google_calendar_event' && <><label>行事曆 ID<input value={nodeConfig.calendar_id || 'primary'} onChange={(event) => updateNode({ config: { calendar_id: event.target.value } })} /></label><label>事件標題<input value={nodeConfig.summary || ''} onChange={(event) => updateNode({ config: { summary: event.target.value } })} /></label><label>開始時間<input type="datetime-local" value={nodeConfig.start || ''} onChange={(event) => updateNode({ config: { start: event.target.value } })} /></label><label>結束時間<input type="datetime-local" value={nodeConfig.end || ''} onChange={(event) => updateNode({ config: { end: event.target.value } })} /></label></>}
              {activeNode.data.nodeType === 'webhook_action' && <label>Webhook HTTPS URL<input value={nodeConfig.url || ''} onChange={(event) => updateNode({ config: { url: event.target.value } })} placeholder="https://hooks.example.com/endpoint" /><small>伺服器管理者需將網域加入允許清單。</small></label>}
              {activeNode.data.nodeType === 'delay' && <label>等待秒數<input type="number" min="0" max="30" value={nodeConfig.seconds ?? 1} onChange={(event) => updateNode({ config: { seconds: Number(event.target.value) } })} /></label>}
              {activeNode.data.nodeType === 'approval' && <label>確認說明<textarea value={nodeConfig.message || ''} onChange={(event) => updateNode({ config: { message: event.target.value } })} placeholder="說明這批資料為何需要人工確認" /></label>}
              {activeNode.data.nodeType === 'webhook_trigger' && <p className="automation-connector-note">儲存並啟用 Flow 後，可產生帶 Bearer Token 的 Webhook URL。</p>}
              {activeNode.data.nodeType === 'merge' && <p className="automation-connector-note">此節點會合併所有上游資料並依記錄識別去重。</p>}
              {activeNode.data.nodeType === 'gmail_send' && <p className="automation-connector-note">需要 Google OAuth 使用者授權。完成授權前不會寄送郵件。</p>}
              <button className="automation-delete-node" onClick={removeActiveNode}>刪除節點</button>
            </div>}
          </aside>}
          {validation && <div className={`automation-validation ${validation.valid ? 'valid' : 'invalid'}`}><strong>{validation.valid ? '流程結構有效' : '流程需要修正'}</strong>{validation.errors.map((item, index) => <span key={index}>{item}</span>)}</div>}
          {run && <div className="automation-run-result" key={runRevision}><div className="automation-side-panel-head"><strong>執行結果 · {run.status === 'completed' ? '完成' : run.status}</strong><button onClick={() => setRun(null)}>×</button></div>{run.error && <p className="muted">{run.error}</p>}{run.output?.steps?.map((step) => <div className="automation-run-step" key={step.node_id}><span>{labels[step.type] || step.type}</span><small>{step.record_count} 筆{step.group_count != null ? ` · 分組 ${step.group_count} 組` : ''}{step.removed != null ? ` · 移除重複 ${step.removed} 筆` : ''}{step.batch_count != null ? ` · 分成 ${step.batch_count} 批` : ''}{step.invalid_count != null ? ` · 待修正 ${step.invalid_count} 筆` : ''}{step.created != null ? ` · 新增提醒 ${step.created}` : ''}{step.deduplicated != null ? ` · 已通知過 ${step.deduplicated} 筆` : ''}{step.sent != null ? ` · 寄出 ${step.sent}` : ''}{step.events != null ? ` · 建立事件 ${step.events}` : ''}</small>{step.action_results?.length > 0 && <details><summary>API 回應</summary><pre>{JSON.stringify(step.action_results, null, 2)}</pre></details>}</div>)}{run.output?.preview?.length > 0 && <details><summary>查看結果資料（前 {run.output.preview.length} 筆）</summary><pre>{JSON.stringify(run.output.preview.slice(0, 10), null, 2)}</pre></details>}</div>}
        </> : <div className="automation-no-flow"><Empty title="選擇或新增 Flow">新 Flow 會以空白畫布建立，你可以自行組合需要的節點。</Empty><button className="primary" onClick={createFlow}>建立 Flow</button></div>}
      </section>
    </div>}
    {projectId && panel === 'google' && <aside className="automation-side-panel automation-google-panel"><div className="automation-side-panel-head"><strong>Google 連線 · {currentProject?.name}</strong><button aria-label="關閉側欄" onClick={() => setPanel('')}>×</button></div><div className="automation-node-settings"><p className="muted">此連線供目前專案的 Flow 使用。Google 會依你選取的 API 範圍要求授權。</p>{['gmail', 'sheets', 'calendar'].map((connector) => <label key={connector} className="automation-scope-choice"><input type="checkbox" checked={googleConnectors.includes(connector)} onChange={(event) => setGoogleConnectors((current) => event.target.checked ? [...current, connector] : current.filter((item) => item !== connector))} />{{ gmail: 'Gmail 寄信', sheets: '讀取 Google Sheets', calendar: '建立 Google 日曆事件' }[connector]}</label>)}<button className="primary" disabled={busy || !googleConnectors.length} onClick={connectGoogle}>{googleResource.data?.connected ? '重新授權所選範圍' : '前往 Google 授權'}</button>{googleResource.data?.connected && <><p className="muted">已連結：{googleResource.data.email}</p><button className="danger" onClick={disconnectGoogle}>解除專案連結</button></>}</div></aside>}
  </main>;
}
