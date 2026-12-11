import { lazy, Suspense, useEffect } from 'react';
import { NavLink, Outlet, useMatch, useNavigate, useParams } from 'react-router-dom';
import { Notice, PageSkeleton } from '../ui';
import { WorkspaceContext } from '../workspaceContext';
import { useResource } from '../api';
const LazyProjectedGraph = lazy(() => import('../LazyProjectedGraph'));

export default function ProjectWorkspace() {
  const { projectId } = useParams();
  const navigate = useNavigate();
  const isGraphPage = Boolean(useMatch('/projects/:projectId/graph'));
  const isOverviewPage = Boolean(useMatch('/projects/:projectId'));
  const projectPath = `/builder/projects/${encodeURIComponent(projectId)}`;
  const projects = useResource('/builder/projects', { keepData: true, timeoutMs: 20000 });
  const context = useResource(`${projectPath}/context`, { keepData: true, timeoutMs: 20000 });
  const overview = useResource(isOverviewPage ? `${projectPath}/overview` : null, { keepData: true, timeoutMs: 45000 });
  const reloadContext = context.reload, reloadOverview = overview.reload;
  useEffect(() => {
    const refresh = () => { reloadContext(); if (isOverviewPage) reloadOverview(); };
    window.addEventListener('project-updated', refresh);
    return () => window.removeEventListener('project-updated', refresh);
  }, [reloadContext, isOverviewPage, reloadOverview]);
  const base = `/projects/${projectId}`;
  const project = context.data?.project || projects.data?.projects?.find((item) => item.id === projectId);
  const canEdit = project?.can_edit ?? false;
  const latestVersion = context.data?.latest_mapping_version;
  return <div className="workspace">
    <header className="project-header">
      <div className="project-identity">
        <label className="project-switch">
          <span className="visually-hidden">切換專案</span>
          <svg className="project-switch-icon" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true"><rect x="3" y="3" width="6" height="6" rx="1.4" /><rect x="11" y="3" width="6" height="6" rx="1.4" /><rect x="3" y="11" width="6" height="6" rx="1.4" /><rect x="11" y="11" width="6" height="6" rx="1.4" /></svg>
          <select aria-label="切換專案" title="切換專案" value={projectId} disabled={projects.loading || !!projects.error} onChange={(event) => { if (window.dispatchEvent(new Event('before-project-switch', { cancelable: true }))) navigate(`/projects/${event.target.value}`); }}>
            {!projects.data?.projects?.some((item) => item.id === projectId) && <option value={projectId}>{project?.name || '載入專案…'}</option>}
            {projects.data?.projects?.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
          </select>
        </label>
        {latestVersion && <span className="project-version" title="目前發布的資料模型版本">v{latestVersion.version}</span>}
        {projects.error && <span className="project-switch-error" role="status">專案清單載入失敗<button onClick={projects.reload}>重試</button></span>}
      </div>
      <nav className="project-tabs" aria-label="專案功能">
        <NavLink to={base} end>概覽</NavLink>{canEdit && <><NavLink to={`${base}/sources`}>資料來源</NavLink><NavLink to={`${base}/pipelines`}>文件流程</NavLink><NavLink to={`${base}/build`}>資料模型</NavLink></>}<NavLink to={`${base}/graph`}>知識圖譜</NavLink><NavLink to={`${base}/ask`}>AI 查詢</NavLink>
      </nav>
    </header>
    {context.error && !project && <Notice error={`專案狀態載入失敗：${context.error}`} onRetry={context.reload} />}
    <main className="workspace-content" key={projectId}>
      {isGraphPage ? <Suspense fallback={<PageSkeleton variant="graph" />}><LazyProjectedGraph projectId={projectId} canEdit={canEdit} /></Suspense> : <WorkspaceContext.Provider value={true}><Suspense fallback={<PageSkeleton />}><Outlet context={{ ...overview, project }} /></Suspense></WorkspaceContext.Provider>}
    </main>
  </div>;
}
