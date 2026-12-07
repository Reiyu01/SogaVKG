import { Component, lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate, Link, useLocation, useParams } from 'react-router-dom';

import Sidebar from './Sidebar';
import FeedbackHost from './FeedbackHost';
import ProjectsPage from './pages/ProjectsPage';
import TeamsPage from './pages/TeamsPage';
import ProjectWorkspace from './pages/ProjectWorkspace';
import ModelWorkspace, { ModelRedirect } from './pages/ModelWorkspace';
import ProjectAskPage from './pages/ProjectAskPage';
import ProjectOverviewPage from './pages/ProjectOverviewPage';
import SourcesPage from './pages/SourcesPage';
import UserGuidePage from './pages/UserGuidePage';
import ProjectApiKeysPage from './pages/ProjectApiKeysPage';
import DataImportPage from './pages/DataImportPage';
import NotificationsPage from './pages/NotificationsPage';
import ResourceLibraryPage from './pages/ResourceLibraryPage';
import DocumentationPage from './pages/DocumentationPage';
import { AuthProvider, useAuth } from './auth';
import { AdminPage, LoginPage } from './pages/AccountPages';
import { NotFoundPage } from './ui';
const DocumentPipelinesPage = lazy(() => import('./pages/DocumentPipelinesPage'));
const AutomationFlowsPage = lazy(() => import('./pages/AutomationFlowsPage'));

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

        <div className="app-routes" id="main-content" tabIndex="-1"><FrontendErrorBoundary resetKey={location.pathname}><Routes>
          <Route path="/" element={<Navigate to="/projects" replace />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/teams" element={<TeamsPage />} />
          <Route path="/guide" element={<UserGuidePage />} />
          <Route path="/guide/docs/:docId" element={<DocumentationPage />} />
          <Route path="/api" element={<ProjectApiKeysPage />} />
          <Route path="/data-import" element={<DataImportPage />} />
          <Route path="/resources" element={<ResourceLibraryPage />} />
          <Route path="/notifications" element={<NotificationsPage />} />
          <Route path="/automation" element={<Suspense fallback={<div className="loading-state">載入自動化 Flow…</div>}><AutomationFlowsPage /></Suspense>} />
          <Route path="/admin" element={<AdminPage />} />
          <Route path="/ask" element={<Navigate to="/projects" replace />} />
          <Route path="/build" element={<Navigate to="/projects" replace />} />
          <Route path="/projects/:projectId" element={<ProjectWorkspace />}>
            <Route index element={<ProjectOverviewPage />} />
            <Route path="mappings" element={<ModelRedirect tab="versions" />} />
            <Route path="sources" element={<SourcesPage />} />
            <Route path="pipelines" element={<Suspense fallback={<div className="loading-state">載入文件流程…</div>}><DocumentPipelinesPage /></Suspense>} />
            <Route path="identity-mappings" element={<ModelRedirect tab="identity" />} />
            <Route path="build" element={<ModelWorkspace />} />
            <Route path="graph" element={null} />
            <Route path="ask" element={<ProjectAskPage />} />
            <Route path="api" element={<ProjectApiRedirect />} />
          </Route>
          <Route path="*" element={<NotFoundPage />} />
        </Routes></FrontendErrorBoundary></div>
      </div>
  );
}

function App() { return <BrowserRouter><AuthProvider><RoutedApp /><FeedbackHost /></AuthProvider></BrowserRouter>; }

export default App;
