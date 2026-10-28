import { useEffect, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { useAuth } from './auth';
import { useResource } from './api';

export default function Sidebar() {
  const [collapsed, setCollapsed] = useState(false);
  const { user, logout } = useAuth();
  const location = useLocation();
  const notifications = useResource('/notifications?limit=1');
  useEffect(() => { notifications.reload(); }, [location.pathname, notifications.reload]);
  useEffect(() => {
    const refresh = () => notifications.reload();
    window.addEventListener('sogavkg-notifications-updated', refresh);
    const timer = window.setInterval(notifications.reload, 30000);
    return () => { window.clearInterval(timer); window.removeEventListener('sogavkg-notifications-updated', refresh); };
  }, [notifications.reload]);
  const unreadCount = notifications.data?.unread_count || 0;
  return <aside className={`sidebar ${collapsed ? 'collapsed' : ''}`} aria-label="全域導覽">
    <div className="brand"><span className="brand-icon" aria-hidden="true">◇</span>{!collapsed && <span className="brand-name">Soga Knowledge</span>}</div>
    <NavLink to="/projects" title="專案列表"><span aria-hidden="true">▦</span>{!collapsed && <span className="nav-label">專案列表</span>}</NavLink>
    <NavLink to="/data-import" title="資料導入"><span aria-hidden="true">⇧</span>{!collapsed && <span className="nav-label">資料導入</span>}</NavLink>
    <NavLink to="/notifications" title={`通知${unreadCount ? `（${unreadCount} 則未讀）` : ''}`}><span aria-hidden="true">♧</span>{!collapsed && <span className="nav-label">通知</span>}{unreadCount > 0 && <span className="sidebar-notification-count">{unreadCount > 99 ? '99+' : unreadCount}</span>}</NavLink>
    <NavLink to="/automation" title="自動化 Flow"><span aria-hidden="true">⑂</span>{!collapsed && <span className="nav-label">自動化 Flow</span>}</NavLink>
    <NavLink to="/api" title="API 整合"><span aria-hidden="true">⌘</span>{!collapsed && <span className="nav-label">API 整合</span>}</NavLink>
    <NavLink to="/guide" title="使用教學"><span aria-hidden="true">?</span>{!collapsed && <span className="nav-label">使用教學</span>}</NavLink>
    {user?.role === 'admin' && <NavLink to="/admin" title="管理者控制台"><span aria-hidden="true">⚙</span>{!collapsed && <span className="nav-label">管理者</span>}</NavLink>}
    <div className="sidebar-footer"><button aria-label={collapsed ? '展開側欄' : '收合側欄'} onClick={() => setCollapsed(!collapsed)}>{collapsed ? '→' : '←'}</button>{!collapsed && <><small style={{ display: 'block', marginTop: 16 }}>{user?.display_name} · {user?.role === 'admin' ? '管理者' : '使用者'}</small><button style={{ marginTop: 8 }} onClick={logout}>登出</button></>}</div>
  </aside>;
}
