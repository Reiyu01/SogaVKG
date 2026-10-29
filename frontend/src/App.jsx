import { lazy, Suspense } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useParams } from 'react-router-dom';

import Sidebar from './Sidebar';
import ProjectsPage from './pages/ProjectsPage';
import ProjectWorkspace from './pages/ProjectWorkspace';
import ModelWorkspace, { ModelRedirect } from './pages/ModelWorkspace';
import ProjectAskPage from './pages/ProjectAskPage';
import ProjectOverviewPage from './pages/ProjectOverviewPage';
import SourcesPage from './pages/SourcesPage';
import UserGuidePage from './pages/UserGuidePage';
import ProjectApiKeysPage from './pages/ProjectApiKeysPage';
import DataImportPage from './pages/DataImportPage';
import NotificationsPage from './pages/NotificationsPage';
import DocumentationPage from './pages/DocumentationPage';
import { AuthProvider, useAuth } from './auth';
import { AdminPage, LoginPage } from './pages/AccountPages';
const DocumentPipelinesPage = lazy(() => import('./pages/DocumentPipelinesPage'));
const AutomationFlowsPage = lazy(() => import('./pages/AutomationFlowsPage'));

function ProjectApiRedirect() {
  const { projectId } = useParams();
  return <Navigate to={`/api?project_id=${encodeURIComponent(projectId)}`} replace />;
}

function RoutedApp() {
  const { user, loading } = useAuth();
  if (loading) return <div className="loading-state startup-loading" role="status"><span className="spinner" />正在確認登入狀態…</div>;
  if (!user) return <LoginPage />;
  return (
      <div className="app-shell">
        <a className="skip-link" href="#main-content">跳至主要內容</a>
        <Sidebar />

        <div className="app-routes" id="main-content" tabIndex="-1"><Routes>
          <Route path="/" element={<Navigate to="/projects" replace />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/guide" element={<UserGuidePage />} />
          <Route path="/guide/docs/:docId" element={<DocumentationPage />} />
          <Route path="/api" element={<ProjectApiKeysPage />} />
          <Route path="/data-import" element={<DataImportPage />} />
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
          <Route path="*" element={<Navigate to="/projects" replace />} />
        </Routes></div>
      </div>
  );
}

function App() { return <BrowserRouter><AuthProvider><RoutedApp /></AuthProvider></BrowserRouter>; }

export default App;
