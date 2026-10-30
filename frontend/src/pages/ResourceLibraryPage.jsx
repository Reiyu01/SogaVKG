import { useMemo, useState } from 'react';
import { Empty, Loading, Notice, PageHeader } from '../ui';
import { useResource } from '../api';

function CubeIcon() {
  return <svg viewBox="0 0 32 32" aria-hidden="true" className="resource-cube-icon">
    <path className="resource-cube-top" d="m16 3.5 11.5 6.3L16 16.2 4.5 9.8 16 3.5Z" />
    <path className="resource-cube-left" d="M4.5 9.8 16 16.2v12.3L4.5 22V9.8Z" />
    <path className="resource-cube-right" d="m27.5 9.8-11.5 6.4v12.3L27.5 22V9.8Z" />
    <path className="resource-cube-edge" d="m4.5 9.8 11.5 6.4 11.5-6.4M16 16.2v12.3" />
  </svg>;
}

function ProjectIcon() {
  return <svg viewBox="0 0 24 24" aria-hidden="true" className="resource-project-icon">
    <path d="M3.5 7.5h6l2 2h9v9.2a1.8 1.8 0 0 1-1.8 1.8H5.3a1.8 1.8 0 0 1-1.8-1.8V7.5Z" />
    <path d="M3.5 10h17" />
  </svg>;
}

export default function ResourceLibraryPage() {
  const resources = useResource('/resource-library/catalog');
  const projects = useResource('/builder/projects');
  const [search, setSearch] = useState('');
  const [collapsedGroups, setCollapsedGroups] = useState({});
  const projectNames = useMemo(() => new Map((projects.data?.projects || []).map((project) => [project.id, project.name])), [projects.data]);
  const groups = useMemo(() => {
    const result = new Map();
    const seen = new Set();
    for (const resource of resources.data?.resources || []) {
      const projectId = resource.source_project_id || resource.visibility_project_id;
      const groupKey = projectId ? `project:${projectId}` : 'shared';
      const group = result.get(groupKey) || { key: groupKey, title: projectId ? projectNames.get(projectId) || '專案資源' : '通用資源區', entities: [] };
      for (const mapping of resource.package?.mappings || []) {
        const entityKey = `${groupKey}:${mapping.entity}`;
        if (seen.has(entityKey)) continue;
        seen.add(entityKey);
        group.entities.push({ key: `${resource.id}:${mapping.entity}`, resource, mapping });
      }
      result.set(groupKey, group);
    }
    const query = search.trim().toLocaleLowerCase();
    return [...result.values()].map((group) => ({
      ...group,
      entities: group.entities.filter(({ resource, mapping }) => !query || [group.title, resource.name, mapping.label, mapping.entity, mapping.ingestion?.source_table].some((value) => String(value || '').toLocaleLowerCase().includes(query))),
    })).filter((group) => group.entities.length).sort((a, b) => a.key === 'shared' ? -1 : b.key === 'shared' ? 1 : a.title.localeCompare(b.title, 'zh-Hant'));
  }, [resources.data, projectNames, search]);

  return <main className="page resource-catalog-page">
    <PageHeader eyebrow="物件管理庫" title="資源庫" description="依資源區或專案瀏覽可存取的資料物件。" />
    {(resources.loading || projects.loading) ? <Loading text="載入物件目錄…" /> : resources.error ? <Notice error={resources.error} onRetry={resources.reload} /> : <>
      <label className="resource-catalog-search"><span>搜尋物件</span><input type="search" value={search} onChange={(event) => setSearch(event.target.value)} placeholder="輸入物件名稱、Entity 或來源資料表" /></label>
      {groups.length ? <div className="resource-catalog-groups">
        {groups.map((group) => {
          const collapsed = Boolean(collapsedGroups[group.key]);
          return <section className={`resource-catalog-group ${group.key === 'shared' ? 'is-shared' : 'is-project'}`} key={group.key}>
            <button className="resource-catalog-group-heading" type="button" aria-expanded={!collapsed} onClick={() => setCollapsedGroups((current) => ({ ...current, [group.key]: !current[group.key] }))}>
              <span className="resource-catalog-group-icon">{group.key === 'shared' ? <CubeIcon /> : <ProjectIcon />}</span>
              <span className="resource-catalog-group-title"><small>{group.key === 'shared' ? 'SHARED RESOURCES' : 'PROJECT'}</small><strong>{group.title}</strong></span>
              <span className="resource-catalog-count">{group.entities.length} 個物件</span>
              <span className={`resource-catalog-chevron ${collapsed ? '' : 'is-open'}`} aria-hidden="true">⌄</span>
            </button>
            {!collapsed && <ul className="resource-catalog-objects">{group.entities.map(({ key, resource, mapping }) => <li className="resource-catalog-object" key={key}>
              <details>
                <summary><span className="resource-catalog-object-icon"><CubeIcon /></span><span className="resource-catalog-object-name"><strong>{mapping.label || mapping.entity}</strong><small><code>{mapping.entity}</code><span>{mapping.ingestion?.source_table || resource.name}</span></small></span><span className="resource-object-kind">資料物件</span><span className="resource-object-expand" aria-hidden="true">＋</span></summary>
                <div className="resource-catalog-detail">
                  <p><strong>來源資料表</strong><span>{mapping.ingestion?.source_table || '未指定'}</span></p>
                  <p><strong>主鍵</strong><span>{mapping.ingestion?.primary_key || '未指定'}</span></p>
                  <p><strong>欄位</strong><span>{Object.keys(mapping.properties || {}).join('、') || '無'}</span></p>
                  <p><strong>關聯</strong><span>{Object.values(mapping.relations || {}).map((relation) => `${relation.label || relation.relationship_type} → ${relation.target?.entity || '未指定'}`).join('；') || '無'}</span></p>
                  <small>資源：{resource.name} · 可見範圍：{{ private: '私人', project: '指定專案', organization: '組織共用' }[resource.visibility_scope] || resource.visibility_scope}</small>
                </div>
              </details>
            </li>)}</ul>}
          </section>;
        })}
      </div> : <Empty title={search ? '找不到符合的物件' : '目前沒有可查看的物件'}>{search ? '試試物件名稱、Entity 名稱或來源資料表。' : '有權查看的通用資源與專案物件會列在這裡。'}</Empty>}
    </>}
  </main>;
}
