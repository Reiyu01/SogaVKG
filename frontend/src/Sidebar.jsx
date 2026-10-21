import { useState } from 'react';
import { NavLink } from 'react-router-dom';

export default function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  return <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="全域導覽">
    <div className="brand"><span className="brand-icon" aria-hidden="true">◇</span>{!collapsed && <span className="brand-name">Soga Knowledge</span>}</div>
    <NavLink to="/projects" title="專案列表"><span aria-hidden="true">▦</span>{!collapsed && <span className="nav-label">專案列表</span>}</NavLink>
    <NavLink to="/guide" title="使用教學"><span aria-hidden="true">?</span>{!collapsed && <span className="nav-label">使用教學</span>}</NavLink>
    <div className="sidebar-footer"><button aria-label={collapsed ? '展開側欄' : '收合側欄'} onClick={() => setCollapsed(!collapsed)}>{collapsed ? '→' : '←'}</button>{!collapsed && <small style={{ display: 'block', marginTop: 16 }}>連接資料 · 理解關係</small>}</div>
  </aside>;
}
