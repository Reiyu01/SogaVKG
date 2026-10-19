import { NavLink, Outlet, useMatch, useParams } from 'react-router-dom';
import LazyProjectedGraph from '../LazyProjectedGraph';

export default function ProjectWorkspace() {
  const { projectId } = useParams();
  const isGraphPage = Boolean(useMatch('/projects/:projectId/graph'));
  const link = ({ isActive }) => ({ padding: '8px 12px', borderRadius: 6, textDecoration: 'none', color: isActive ? '#185fa5' : '#555', background: isActive ? '#e6f1fb' : 'transparent' });
  return <div style={{ flex: 1, minWidth: 0, minHeight: 0, display: 'flex', flexDirection: 'column', overflow: 'hidden' }}>
    <nav style={{ flexShrink: 0, padding: '14px 28px', borderBottom: '1px solid #eee', display: 'flex', gap: 8, flexWrap: 'wrap' }}>
      <NavLink to={`/projects/${projectId}`} end style={link}>概覽</NavLink>
      <NavLink to={`/projects/${projectId}/mappings`} style={link}>Mapping 版本</NavLink>
      <NavLink to={`/projects/${projectId}/sources`} style={link}>資料來源</NavLink>
      <NavLink to={`/projects/${projectId}/build`} style={link}>資料模型</NavLink>
      <NavLink to={`/projects/${projectId}/identity-mappings`} style={link}>Identity Mapping</NavLink>
      <NavLink to={`/projects/${projectId}/relation-rules`} style={link}>Relation Rules</NavLink>
      <NavLink to={`/projects/${projectId}/graph`} style={link}>知識圖譜</NavLink>
      <NavLink to={`/projects/${projectId}/ask`} style={link}>AI 檢索</NavLink>
    </nav>
    <main style={{ flex: 1, minHeight: 0, minWidth: 0, overflow: 'hidden', display: 'flex', position: 'relative' }}>
      {isGraphPage
        ? <div style={{ flex: 1, minHeight: 0, minWidth: 0, display: 'flex', overflow: 'hidden' }}><LazyProjectedGraph projectId={projectId} /></div>
        : <div style={{ flex: 1, minHeight: 0, minWidth: 0, display: 'flex', overflow: 'auto' }}><Outlet /></div>}
    </main>
  </div>;
}
