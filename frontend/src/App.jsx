import { BrowserRouter, Routes, Route, Navigate } from 'react-router-dom';

import Sidebar from './Sidebar';
import ProjectsPage from './pages/ProjectsPage';
import ProjectWorkspace from './pages/ProjectWorkspace';
import ProjectBuildPage from './pages/ProjectBuildPage';
import ProjectAskPage from './pages/ProjectAskPage';
import ProjectOverviewPage from './pages/ProjectOverviewPage';
import MappingVersionsPage from './pages/MappingVersionsPage';
import SourcesPage from './pages/SourcesPage';
import IdentityMappingsPage from './pages/IdentityMappingsPage';
import RelationRulesPage from './pages/RelationRulesPage';
import UserGuidePage from './pages/UserGuidePage';

function App() {
  return (
    <BrowserRouter>
      <div
        style={{
          display: 'flex',
          width: '100%',
          height: '100%',
        }}
      >
        <Sidebar />

        <Routes>
          <Route path="/" element={<Navigate to="/projects" replace />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/guide" element={<UserGuidePage />} />
          <Route path="/ask" element={<Navigate to="/projects" replace />} />
          <Route path="/build" element={<Navigate to="/projects" replace />} />
          <Route path="/projects/:projectId" element={<ProjectWorkspace />}>
            <Route index element={<ProjectOverviewPage />} />
            <Route path="mappings" element={<MappingVersionsPage />} />
            <Route path="sources" element={<SourcesPage />} />
            <Route path="identity-mappings" element={<IdentityMappingsPage />} />
            <Route path="relation-rules" element={<RelationRulesPage />} />
            <Route path="build" element={<ProjectBuildPage />} />
            <Route path="graph" element={null} />
            <Route path="ask" element={<ProjectAskPage />} />
          </Route>
        </Routes>
      </div>
    </BrowserRouter>
  );
}

export default App;
