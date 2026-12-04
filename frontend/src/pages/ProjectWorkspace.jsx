import { lazy, Suspense, useEffect } from 'react';
import { NavLink, Outlet, useMatch, useNavigate, useParams } from 'react-router-dom';
import { Badge, Loading, Notice } from '../ui';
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
  const status = isOverviewPage ? overview.data?.draft_status : null;
  const project = context.data?.project || projects.data?.projects?.find((item) => item.id === projectId);
  const canEdit = project?.can_edit ?? false;
  const latestVersion = context.data?.latest_mapping_version;
  return <div className="workspace">
    <div className="project-bar"><div className="project-context"><span className="eyebrow">專案工作區</span><label className="project-switch">
      <select aria-label="切換專案" value={projectId} disabled={projects.loading || !!projects.error} onChange={(event) => { if (window.dispatchEvent(new Event('before-project-switch', { cancelable: true }))) navigate(`/projects/${event.target.value}`); }}>
        {!projects.data?.projects?.some((item) => item.id === projectId) && <option value={projectId}>{project?.name || '載入專案…'}</option>}
        {projects.data?.projects?.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
      </select></label></div>
      {projects.error && <div className="project-switch-error" role="status">專案清單載入失敗，暫時無法切換。<button onClick={projects.reload}>重試</button></div>}
      {status && <Badge tone={status === 'published' ? 'good' : 'warning'}>{{ no_draft: '尚未設定資料模型', unpublished: '有未發布變更', published: '已建立版本快照' }[status]}</Badge>}
      {latestVersion && <small>版本 v{latestVersion.version}</small>}
    </div>
    <nav className="project-tabs" aria-label="專案功能">
      <NavLink to={base} end>概覽</NavLink>{canEdit && <><NavLink to={`${base}/sources`}>資料來源</NavLink><NavLink to={`${base}/pipelines`}>文件流程</NavLink><NavLink to={`${base}/build`}>資料模型</NavLink></>}<NavLink to={`${base}/graph`}>知識圖譜</NavLink><NavLink to={`${base}/ask`}>AI 查詢</NavLink>
    </nav>
    {context.error && !project && <Notice error={`專案狀態載入失敗：${context.error}`} onRetry={context.reload} />}
    <main className="workspace-content" key={projectId}>
      {isGraphPage ? <Suspense fallback={<Loading text="正在載入圖譜工作區…" />}><LazyProjectedGraph projectId={projectId} /></Suspense> : <Outlet context={{ ...overview, project }} />}
    </main>
  </div>;
}
