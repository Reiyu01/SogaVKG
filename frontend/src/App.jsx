import { Component, lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate, Link, useLocation, useParams } from 'react-router-dom';

import Sidebar from './Sidebar';
import FeedbackHost from './FeedbackHost';
import ProjectsPage from './pages/ProjectsPage';
import { AuthProvider, useAuth } from './auth';
import { AdminPage, LoginPage } from './pages/AccountPages';
import { NotFoundPage, PageSkeleton } from './ui';

// Routes load on demand so the first visit only downloads the project list.
const TeamsPage = lazy(() => import('./pages/TeamsPage'));
const ProjectWorkspace = lazy(() => import('./pages/ProjectWorkspace'));
const ModelWorkspace = lazy(() => import('./pages/ModelWorkspace'));
const ProjectAskPage = lazy(() => import('./pages/ProjectAskPage'));
const ProjectOverviewPage = lazy(() => import('./pages/ProjectOverviewPage'));
const SourcesPage = lazy(() => import('./pages/SourcesPage'));
const UserGuidePage = lazy(() => import('./pages/UserGuidePage'));
const ProjectApiKeysPage = lazy(() => import('./pages/ProjectApiKeysPage'));
const DataImportPage = lazy(() => import('./pages/DataImportPage'));
const NotificationsPage = lazy(() => import('./pages/NotificationsPage'));
const ResourceLibraryPage = lazy(() => import('./pages/ResourceLibraryPage'));
const DocumentationPage = lazy(() => import('./pages/DocumentationPage'));
const DocumentPipelinesPage = lazy(() => import('./pages/DocumentPipelinesPage'));
const AutomationFlowsPage = lazy(() => import('./pages/AutomationFlowsPage'));

function ModelRedirect({ tab }) {
  const { projectId } = useParams();
  return <Navigate replace to={`/projects/${projectId}/build?tab=${tab}`} />;
}

function ProjectApiRedirect() {
  const { projectId } = useParams();
  return <Navigate to={`/api?project_id=${encodeURIComponent(projectId)}`} replace />;
}

class FrontendErrorBoundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  componentDidUpdate(previousProps) {
    if (this.state.failed && previousProps.resetKey !== this.props.resetKey) this.setState({ failed: false });
  }
  render() {
    if (this.state.failed) return <main className="page"><section className="error-boundary" role="alert"><h1>頁面載入時發生問題</h1><p>目前頁面無法正常顯示。重新載入頁面，或回到專案列表繼續操作。</p><div className="actions"><button className="primary" onClick={() => window.location.reload()}>重新載入頁面</button><Link className="button" to="/projects">返回專案列表</Link></div></section></main>;
    return this.props.children;
  }
}

function RoutedApp() {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="loading-state startup-loading" role="status"><span className="spinner" />正在確認登入狀態…</div>;
  if (!user) return <LoginPage />;
  return (
      <div className="app-shell">
        <a className="skip-link" href="#main-content">跳至主要內容</a>
        <Sidebar />

        <div className="app-routes" id="main-content" tabIndex="-1"><FrontendErrorBoundary resetKey={location.pathname}><Suspense fallback={<PageSkeleton />}><Routes>
          <Route path="/" element={<Navigate to="/projects" replace />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/teams" element={<TeamsPage />} />
          <Route path="/guide" element={<UserGuidePage />} />
          <Route path="/guide/docs/:docId" element={<DocumentationPage />} />
          <Route path="/api" element={<ProjectApiKeysPage />} />
          <Route path="/data-import" element={<DataImportPage />} />
          <Route path="/resources" element={<ResourceLibraryPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/automation" element={<AutomationFlowsPage />} />
          <Route path="/admin" element={<AdminPage />} />
          <Route path="/ask" element={<Navigate to="/projects" replace />} />
          <Route path="/build" element={<Navigate to="/projects" replace />} />
          <Route path="/projects/:projectId" element={<ProjectWorkspace />}>
            <Route index element={<ProjectOverviewPage />} />
            <Route path="mappings" element={<ModelRedirect tab="versions" />} />
            <Route path="sources" element={<SourcesPage />} />
            <Route path="pipelines" element={<DocumentPipelinesPage />} />
            <Route path="identity-mappings" element={<ModelRedirect tab="identity" />} />
            <Route path="build" element={<ModelWorkspace />} />
            <Route path="graph" element={null} />
            <Route path="ask" element={<ProjectAskPage />} />
            <Route path="api" element={<ProjectApiRedirect />} />
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Routes></Suspense></FrontendErrorBoundary></div>
      </div>
  );
}

function App() { return <BrowserRouter><AuthProvider><RoutedApp /><FeedbackHost /></AuthProvider></BrowserRouter>; }

export default App;
