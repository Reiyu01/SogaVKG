import { useEffect, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import BuildPage from './BuildPage';
import IdentityMappingsPage from './IdentityMappingsPage';
import MappingVersionsPage from './MappingVersionsPage';
import MappingYamlPage from './MappingYamlPage';
import { Badge, Empty, Loading, MoreMenu, Notice, ToastNotice } from '../ui';
import { invalidateProjectView, request, useProjectList, useResource, useUnsavedChanges } from '../api';
import { ProjectListPagination, ProjectListSearch } from './ProjectListPagination';
import { confirmDialog } from '../feedback';

const columns = (mapping) => [...new Set([mapping?.ingestion?.primary_key, ...Object.values(mapping?.properties || {}).map((item) => item.column)].filter(Boolean))];
const tabs = [['entities', '資料類型與欄位'], ['relations', '資料關係'], ['identity', '概念對齊'], ['publish', '檢查與發布'], ['versions', '版本紀錄'], ['yaml', 'YAML']];

export default function ModelWorkspace() {
  const { projectId } = useParams();
  const [params, setParams] = useSearchParams();
  const tab = params.get('tab') || 'entities';
  const project = encodeURIComponent(projectId);
  const mappingPath = `/builder/mappings?project_id=${project}&source_names=true`;
  const entityPage = useProjectList(tab === 'entities' ? mappingPath : null);
  const relationModel = useProjectList(tab === 'relations' ? `${mappingPath}&has_relations=true` : null);
  const publishModel = useResource(tab === 'publish' ? `${mappingPath}&limit=1` : null, { timeoutMs: 45000 });
  const resource = tab === 'entities' ? entityPage : tab === 'relations' ? relationModel : publishModel;
  const sources = useResource(tab === 'publish' ? `/builder/sources?project_id=${project}&limit=1&active_only=true` : null,
    { timeoutMs: 20000 });
  const mappings = resource.data?.mappings || [];
  const [editing, setEditing] = useState(null);
  const [editingBaseline, setEditingBaseline] = useState(null);
  const [relation, setRelation] = useState(null);
  const relationOptions = useResource(tab === 'relations'
    ? `/builder/projects/${project}/mapping-options` : null, { keepData: true, timeoutMs: 45000 });
  const options = relationOptions.data?.mappings || [];
  const mappingDetail = (entity) => entity
    ? `/builder/mapping/${encodeURIComponent(entity)}?project_id=${project}` : null;
  const sourceDetail = useResource(tab === 'relations' ? mappingDetail(relation?.source) : null, { timeoutMs: 20000 });
  const targetDetail = useResource(tab === 'relations' ? mappingDetail(relation?.target) : null, { timeoutMs: 20000 });
  const [relationBaseline, setRelationBaseline] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [validation, setValidation] = useState(null);
  const [changedEntities, setChangedEntities] = useState(() => new Set());
  const reloadModel = resource.reload, reloadSources = sources.reload, reloadOptions = relationOptions.reload;
  useUnsavedChanges((tab === 'entities' && !!editing && JSON.stringify(editing) !== editingBaseline) || (tab === 'relations' && !!relation && JSON.stringify(relation) !== relationBaseline));
  function editRelation(value) { setRelationBaseline(JSON.stringify(value)); setRelation(value); }
  useEffect(() => {
    const refresh = () => { reloadModel(); reloadSources(); reloadOptions(); setValidation(null); };
    window.addEventListener('project-updated', refresh);
    return () => window.removeEventListener('project-updated', refresh);
  }, [reloadModel, reloadSources, reloadOptions]);
  const sourceName = (mapping) => mapping?.ingestion?.source_id
    ? (resource.data?.source_names?.[mapping.ingestion.source_id] || relationOptions.data?.source_names?.[mapping.ingestion.source_id] || '來源已移除')
    : '自動解析來源';
  async function saveMapping(mapping) {
    const result = await request('/builder/mapping', { method: 'POST', body: JSON.stringify({ ...mapping, project_id: projectId }) });
    setChangedEntities((current) => new Set([...current, mapping.entity]));
    invalidateProjectView(projectId, { clearDraft: true }); resource.reload(); setValidation(null);
    const indexNotice = result?.schema_index?.status === 'scheduled'
      ? ' 資料結構索引已排程更新。'
      : result?.schema_index?.status === 'lexical_fallback'
        ? ' 語意搜尋模型（Embedding）尚未設定，AI 查詢目前會使用關鍵字排序。'
        : '';
    setNotice(`模型已儲存。${indexNotice} 請至「檢查與發布」驗證並保存版本。`);
  }
  async function perform(task) {
    if (busy) return;
    setBusy(true); setError(''); setNotice('');
    try { await task(); } catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  const buildRequest = () => {
    const source = sources.data?.sources?.find((item) => item.active);
    if (!source) throw new Error('請先新增並啟用資料來源。');
    return {
      project_id: projectId,
      source_id: source.id,
      validation_scope: changedEntities.size ? 'affected' : 'project',
      entity_names: [...changedEntities],
    };
  };
  const relations = mappings.flatMap((mapping) => Object.entries(mapping.relations || {}).map(([name, definition]) => ({ mapping, name, definition })));
  const relationSource = mappings.find((item) => item.entity === relation?.source) || sourceDetail.data;
  const relationTarget = mappings.find((item) => item.entity === relation?.target) || targetDetail.data;
  const relationError = tab === 'relations' ? relationOptions.error || sourceDetail.error || targetDetail.error : '';
  const relationState = relationModel.keyword ? '找不到符合的資料關聯' : '尚未設定資料關聯';

  return <div className="page">
    {tab === 'configure' ? <div className="focus-bar">
      <Link className="focus-back" to="?tab=entities"><span aria-hidden="true">←</span> 返回資料模型</Link>
      <h1 className="focus-title">新增／連接資料</h1>
    </div> : <div className="sub-tabs-bar">
      <h1 className="visually-hidden">資料模型</h1>
      <nav className="sub-tabs" aria-label="資料模型功能">{tabs.map(([value, label]) => <Link key={value} className={tab === value ? 'active' : ''} aria-current={tab === value ? 'page' : undefined} to={`?tab=${value}`}>{label}</Link>)}</nav>
      <Link className="button primary" to="?tab=configure">＋ 新增／連接資料</Link>
    </div>}
    <Notice error={error || resource.error || sources.error || relationError} onRetry={resource.error || sources.error || relationError ? () => { resource.reload(); sources.reload(); relationOptions.reload(); sourceDetail.reload(); targetDetail.reload(); } : undefined} /><ToastNotice message={notice} />
    {tab === 'entities' && <ProjectListSearch list={entityPage} label="搜尋資料類型或資料表" />}
    {tab === 'relations' && <ProjectListSearch list={relationModel} label="搜尋關係來源資料類型" />}
    {tab === 'configure' ? <BuildPage key={projectId} projectId={projectId} initialSourceId={params.get('source_id')} /> : tab === 'identity' ? <IdentityMappingsPage /> : tab === 'versions' ? <MappingVersionsPage /> : tab === 'yaml' ? <MappingYamlPage key={projectId} /> : (resource.loading && !resource.data) || (sources.loading && !sources.data) ? <Loading /> : <>
      {tab === 'entities' && <>
        {!mappings.length ? entityPage.keyword ? <Empty title="找不到符合的資料類型" /> : <Empty title="從來源建立第一個資料類型" action={<Link className="button primary" to="?tab=configure">開始設定</Link>}>資料類型與欄位由你的來源決定，也能選擇適合的範本協助命名。</Empty> : <div className="card-grid">{mappings.map((mapping) => <article className="card data-model-entity-card" key={mapping.entity}>
          <div className="row-between"><Badge>{sourceName(mapping)}</Badge><small>{Object.keys(mapping.properties || {}).length} 個欄位</small></div>
          <h3 style={{ marginTop: 14 }}>{mapping.label || mapping.entity}</h3><p className="muted">{mapping.entity} · {mapping.ingestion?.source_table}</p>
          {mapping.description && <p className="muted">{mapping.description}</p>}
          <p className="muted">圖譜實例名稱：{mapping.display_property || (mapping.properties?.name ? 'name（自動）' : mapping.properties?.title ? 'title（自動）' : mapping.properties?.label ? 'label（自動）' : '主鍵（預設）')}</p>
          <div className="actions">{Object.keys(mapping.properties || {}).slice(0, 6).map((field) => <Badge key={field}>{field}</Badge>)}</div>
          <div className="actions data-model-entity-actions"><button disabled={busy} onClick={() => { setEditingBaseline(JSON.stringify(mapping)); setEditing(structuredClone(mapping)); }}>編輯欄位設定</button><Link className="button ghost" to="?tab=relations">管理關係</Link><MoreMenu label={`資料類型「${mapping.label || mapping.entity}」更多操作`} items={[{ label: '編輯 YAML', disabled: busy, onSelect: () => setParams({ tab: 'yaml', entity: mapping.entity }) }, { label: '移除資料類型', danger: true, disabled: busy, onSelect: async () => {
            if (!(await confirmDialog({ title: `移除資料類型「${mapping.label || mapping.entity}」？`, message: '它的欄位設定、相關關係與概念對齊都會一併移除。原始來源資料不會刪除。', confirmLabel: '移除資料類型', danger: true }))) return;
            perform(async () => {
              await request(`/builder/mapping/${encodeURIComponent(mapping.entity)}?project_id=${encodeURIComponent(projectId)}`, { method: 'DELETE' });
              invalidateProjectView(projectId, { clearDraft: true }); resource.reload(); setValidation(null);
              setNotice(`已移除「${mapping.label || mapping.entity}」資料類型對應設定；原始資料未刪除。`);
            });
          } }]} /></div>
        </article>)}</div>}
        <ProjectListPagination list={entityPage} />
        {editing && <section className="card"><h3>編輯 {editing.entity}</h3><form onSubmit={(event) => { event.preventDefault(); perform(async () => { await saveMapping(editing); setEditing(null); }); }}>
          <div className="form-grid"><label>資料類型顯示名稱<input required value={editing.label || editing.entity} onChange={(event) => setEditing({ ...editing, label: event.target.value })} /></label></div>
          <div className="mapping-description-field" style={{ marginTop: 14 }}><label htmlFor="mapping-description">資料類型語意描述</label><textarea id="mapping-description" rows={3} maxLength={1200} value={editing.description || ''} onChange={(event) => setEditing({ ...editing, description: event.target.value })} placeholder="說明此資料類型代表的領域概念與記錄內容。" /><span className="row-between"><small>AI 查詢會先依這段描述尋找相關資料表結構；不會傳送資料列。</small><button type="button" disabled={busy} onClick={() => perform(async () => { const result = await request(`/builder/projects/${encodeURIComponent(projectId)}/schema-description`, { method: 'POST', body: JSON.stringify({ entity: editing.entity, label: editing.label || editing.entity, description: editing.description || '', properties: editing.properties, relations: editing.relations }) }); setEditing({ ...editing, description: result.description || '' }); })}>{busy ? 'AI 撰寫中…' : '由 AI 生成'}</button></span></div>
          <div className="form-grid" style={{ marginTop: 14 }}><label>圖譜節點顯示欄位<select value={editing.display_property || ''} onChange={(event) => setEditing({ ...editing, display_property: event.target.value || null })}><option value="">自動（優先 name／title／label，否則主鍵）</option>{Object.entries(editing.properties || {}).map(([field, definition]) => <option key={field} value={field}>{field} · {definition.column}</option>)}</select><small>選擇實例節點上顯示的欄位；主鍵仍用於資料識別和關聯。</small></label></div>
          <div className="table-scroll" style={{ marginTop: 16 }}><table><thead><tr><th>語意欄位</th><th>來源欄位</th><th>顯示名稱</th><th>允許搜尋</th><th>納入詞彙表 <span title="收錄原始詞值與來源欄位，供 AI 查詢時找候選值；相似寫法不會自動合併。" aria-label="詞彙表說明" role="img">ⓘ</span></th></tr></thead><tbody>{Object.entries(editing.properties).map(([field, definition]) => <tr key={field}>
            <td>{field}</td><td>{definition.column}</td><td><input aria-label={`${field} 顯示名稱`} value={definition.label || field} onChange={(event) => setEditing({ ...editing, properties: { ...editing.properties, [field]: { ...definition, label: event.target.value } } })} /></td>
            <td><input type="checkbox" aria-label={`${field} 允許搜尋`} checked={!!(definition.searchable || definition.fulltext)} onChange={(event) => setEditing({ ...editing, properties: { ...editing.properties, [field]: { ...definition, searchable: event.target.checked, fulltext: event.target.checked } } })} /></td>
            <td><input type="checkbox" aria-label={`${field} 納入詞彙表`} checked={!!definition.vocabulary_index} onChange={(event) => setEditing({ ...editing, properties: { ...editing.properties, [field]: { ...definition, vocabulary_index: event.target.checked } } })} /></td>
          </tr>)}</tbody></table></div><div className="actions" style={{ marginTop: 18 }}><button className="primary" disabled={busy}>{busy ? '儲存中…' : '儲存變更'}</button><button type="button" disabled={busy} onClick={() => setEditing(null)}>取消</button></div>
        </form></section>}
      </>}
      {tab === 'relations' && <>
        <div className="card row-between"><div><h3>資料關聯</h3><p className="muted">透過連結欄位建立資料間的關係，提供圖譜展開與 AI 跨來源查詢。</p><Link to="?tab=identity">兩個來源描述同一概念？改用概念對齊 →</Link></div><button className="primary" disabled={options.length < 1 || busy} onClick={() => editRelation({ source: options[0]?.entity || '', name: '', label: '', target: '', foreignKey: '', targetKey: '', display: '' })}>新增資料關聯</button></div>
        {relations.length ? <div className="card table-scroll" style={{ marginTop: 18 }}><table><thead><tr><th>來源</th><th>關係</th><th>目標</th><th>連結欄位</th><th>操作</th></tr></thead><tbody>{relations.map(({ mapping, name, definition }) => <tr key={`${mapping.entity}:${name}`}>
          <td>{mapping.label || mapping.entity}<div><small>{sourceName(mapping)}</small></div></td><td>{definition.label || name}</td><td>{definition.target?.entity}</td><td>{definition.ingestion?.foreign_key} → {definition.ingestion?.target_key || '目標主鍵'}</td>
          <td><div className="actions"><button disabled={busy} onClick={() => editRelation({ originalName: name, source: mapping.entity, name, label: definition.label || name, target: definition.target?.entity, foreignKey: definition.ingestion?.foreign_key, targetKey: definition.ingestion?.target_key || options.find((m) => m.entity === definition.target?.entity)?.ingestion?.primary_key, display: definition.display?.property || '' })}>編輯</button><button className="danger" disabled={busy} onClick={async () => { if (await confirmDialog({ title: `移除「${definition.label || name}」關係？`, message: `${mapping.entity} 與其他資料之間的這條關係會被移除。原始資料不會刪除。`, confirmLabel: '移除關係', danger: true })) perform(async () => { const next = structuredClone(mapping); delete next.relations[name]; await saveMapping(next); }); }}>移除</button></div></td>
        </tr>)}</tbody></table></div> : <Empty title={relationState}>選擇來源與目標資料類型，指定對應的連結欄位。</Empty>}
        <ProjectListPagination list={relationModel} />
        {relation && <section className="card" style={{ marginTop: 20 }}><h3>{relation.originalName ? '編輯' : '新增'}資料關聯</h3><form onSubmit={(event) => { event.preventDefault(); perform(async () => {
          if (!relationSource || !relationTarget) throw new Error('請先選擇來源與目標資料類型。');
          if (!relation.originalName && relationSource.relations?.[relation.name]) throw new Error('此關係識別名稱已存在，請選擇其他名稱。');
          const next = structuredClone(relationSource);
          next.relations = { ...next.relations, [relation.name]: { ...(next.relations?.[relation.name] || {}), label: relation.label || relation.name, target: { entity: relation.target }, ingestion: { foreign_key: relation.foreignKey, target_key: relation.targetKey }, ...(relation.display ? { display: { property: relation.display } } : { display: {} }) } };
          await saveMapping(next); setRelation(null); setRelationBaseline(null);
        }); }}>
          <div className="form-grid">
            <label>來源資料類型<select required disabled={!!relation.originalName} value={relation.source} onChange={(e) => setRelation({ ...relation, source: e.target.value, foreignKey: '' })}>{options.map((m) => <option key={m.entity} value={m.entity}>{m.label || m.entity} · {sourceName(m)}</option>)}</select></label>
            <label>來源連結欄位<select required value={relation.foreignKey} onChange={(e) => setRelation({ ...relation, foreignKey: e.target.value })}><option value="">選擇欄位</option>{columns(relationSource).map((field) => <option key={field}>{field}</option>)}</select></label>
            <label>目標資料類型<select required value={relation.target} onChange={(e) => setRelation({ ...relation, target: e.target.value, targetKey: '', display: '' })}><option value="">選擇資料類型</option>{options.map((m) => <option key={m.entity} value={m.entity}>{m.label || m.entity} · {sourceName(m)}</option>)}</select></label>
            <label>目標唯一欄位<select required value={relation.targetKey} onChange={(e) => setRelation({ ...relation, targetKey: e.target.value })}><option value="">選擇欄位</option>{columns(relationTarget).map((field) => <option key={field}>{field}</option>)}</select></label>
            <label>關係識別名稱<input required pattern="[A-Za-z_][A-Za-z0-9_]*" title="使用英文字母、數字或底線，開頭不能是數字" disabled={!!relation.originalName} value={relation.name} onChange={(e) => setRelation({ ...relation, name: e.target.value })} placeholder="例如 related_to" /></label>
            <label>關係顯示名稱<input value={relation.label} onChange={(e) => setRelation({ ...relation, label: e.target.value })} placeholder="依你的領域命名" /></label>
            <label>目標顯示欄位（選填）<select value={relation.display} onChange={(e) => setRelation({ ...relation, display: e.target.value })}><option value="">預設</option>{Object.keys(relationTarget?.properties || {}).map((field) => <option key={field}>{field}</option>)}</select></label>
          </div><Notice>儲存後會更新共用對應設定；「檢查與發布」會確認本次異動與直接關聯來源的欄位存在，不會重新掃描所有資料列。</Notice>
          <div className="actions"><button className="primary" disabled={busy || !relationSource || !relationTarget}>儲存關係</button><button type="button" disabled={busy} onClick={() => { setRelation(null); setRelationBaseline(null); }}>取消</button></div>
        </form></section>}
      </>}
      {tab === 'publish' && <section className="card"><h3>驗證模型與關係</h3><p className="muted">{changedEntities.size ? `檢查本次異動（${[...changedEntities].join('、')}）及其直接關聯來源的欄位；不掃描無關來源或全表資料。` : '檢查專案內資料類型、欄位對應設定、關聯與概念對齊設定；不重新掃描來源資料。'}發布會保存設定版本。</p>
          <div className="actions"><button disabled={busy || !mappings.length} onClick={() => perform(async () => { const result = await request(`/builder/projects/${projectId}/validate-mappings`, { method: 'POST', body: JSON.stringify(buildRequest()) }); setValidation(result); })}>{busy ? '處理中…' : '執行檢查'}</button>
          <button className="primary" disabled={busy || !validation?.valid} onClick={() => perform(async () => { const result = await request('/builder/build', { method: 'POST', body: JSON.stringify(buildRequest()) }); invalidateProjectView(projectId); setNotice(`已發布 v${result.mapping_version.version}，可前往版本紀錄檢視。`); setValidation(null); setChangedEntities(new Set()); })}>發布版本</button>
        </div>{validation && <><Notice error={!validation.valid ? '模型尚未通過檢查，請修正下列問題。' : undefined}>{validation.valid ? '設定檢查通過，可以發布。' : null}</Notice><ul>{validation.errors?.map((text) => <li key={text} style={{ color: 'var(--danger)' }}>{text}</li>)}{validation.warnings?.map((text) => <li key={text} style={{ color: 'var(--warning)' }}>{text}</li>)}</ul></>}
      </section>}
    </>}
  </div>;
}
