import { useEffect, useState } from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import { useAuth } from './auth';
import { useResource } from './api';
import ThemeToggle from './ThemeToggle';
import { BrandMark } from './Brand';

const sections = [
  { title: '工作空間', items: [
    { to: '/projects', label: '專案列表', icon: 'projects' },
      { to: '/teams', label: '團隊與共享', icon: 'teams' },
    { to: '/data-import', label: '資料導入', icon: 'import' },
    { to: '/resources', label: '資源庫', icon: 'resources' },
  ] },
  { title: '整合與管理', items: [
    { to: '/notifications', label: '通知', icon: 'notifications' },
    { to: '/automation', label: '自動化流程', icon: 'automation' },
    { to: '/api', label: 'API 整合', icon: 'api' },
    { to: '/guide', label: '使用教學', icon: 'guide' },
  ] },
];

function Icon({ name }) {
  const paths = {
    projects: <><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="3.5" y="13.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" /></>,
    teams: <><circle cx="9" cy="8" r="3" /><path d="M3.5 19v-1.5a5.5 5.5 0 0 1 11 0V19z" /><path d="M16 5.5a3 3 0 0 1 0 5.7M17 14a4.5 4.5 0 0 1 3.5 4.4V19h-4" /></>,
    import: <><path d="M12 15V3m0 0L7.5 7.5M12 3l4.5 4.5" /><path d="M5 13v6a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2v-6" /></>,
    resources: <><path d="M4 6.5A2.5 2.5 0 0 1 6.5 4H20v14H6.5A2.5 2.5 0 0 1 4 15.5z" /><path d="M4 7h13M8 10h8M8 13h6" /></>,
    notifications: <><path d="M18 9a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" /><path d="M10 21h4" /></>,
    automation: <><circle cx="6" cy="5" r="2" /><circle cx="18" cy="19" r="2" /><circle cx="18" cy="5" r="2" /><path d="M8 5h5a5 5 0 0 1 5 5v7" /><path d="M6 7v10a2 2 0 0 0 2 2h8" /></>,
    api: <><path d="M8 8 4 12l4 4M16 8l4 4-4 4M14 5l-4 14" /></>,
    guide: <><circle cx="12" cy="12" r="9" /><path d="M9.6 9a2.5 2.5 0 1 1 4.2 1.8c-1.1 1-1.8 1.3-1.8 3" /><path d="M12 17.5h.01" /></>,
    admin: <><path d="M12 3 14 5.2l3-.2.8 2.9 2.5 1.6-1 2.8 1 2.8-2.5 1.6-.8 2.9-3-.2L12 22l-2-2.2-3 .2-.8-2.9-2.5-1.6 1-2.8-1-2.8 2.5-1.6L7 5l3 .2L12 3Z" /><circle cx="12" cy="12" r="3" /></>,
    menu: <><path d="M4 7h16M4 12h16M4 17h16" /></>,
    collapse: <><path d="m14 6-6 6 6 6" /><path d="M4 4v16" /></>,
    expand: <><path d="m10 6 6 6-6 6" /><path d="M20 4v16" /></>,
    logout: <><path d="M10 17l5-5-5-5M15 12H3" /><path d="M12 3h6a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2h-6" /></>,
    close: <><path d="m6 6 12 12M18 6 6 18" /></>,
  };
  return <svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">{paths[name]}</svg>;
}

export default function Sidebar() {
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem('sogavkg:sidebar-collapsed') === 'true'; } catch { return false; }
  });
  const [mobileOpen, setMobileOpen] = useState(false);
  const { user, logout } = useAuth();
  const location = useLocation();
  const { data: notifications, loading: notificationsLoading, reload: reloadNotifications } =
    useResource('/notifications?limit=1', { keepData: true, timeoutMs: 20000 });
  useEffect(() => { setMobileOpen(false); }, [location.pathname]);
  useEffect(() => {
    if (!mobileOpen) return undefined;
    const closeOnEscape = (event) => { if (event.key === 'Escape') setMobileOpen(false); };
    window.addEventListener('keydown', closeOnEscape);
    return () => window.removeEventListener('keydown', closeOnEscape);
  }, [mobileOpen]);
  useEffect(() => {
    if (notificationsLoading) return undefined;
    window.addEventListener('sogavkg-notifications-updated', reloadNotifications);
    const timer = window.setTimeout(reloadNotifications, 30000);
    return () => { window.clearTimeout(timer); window.removeEventListener('sogavkg-notifications-updated', reloadNotifications); };
  }, [notificationsLoading, reloadNotifications]);
  useEffect(() => {
    try { localStorage.setItem('sogavkg:sidebar-collapsed', String(collapsed)); } catch { /* Keep navigation usable without storage. */ }
  }, [collapsed]);

  const unreadCount = notifications?.unread_count || 0;
  const initials = (user?.display_name || user?.email || 'U').trim().slice(0, 1).toLocaleUpperCase();
  const navLink = ({ to, label, icon }) => <NavLink key={to} to={to} end={to === '/projects'} title={label} aria-label={label} onClick={() => setMobileOpen(false)}>
    <Icon name={icon} /><span className="nav-label">{label}</span>
    {to === '/notifications' && unreadCount > 0 && <span className="sidebar-notification-count">{unreadCount > 99 ? '99+' : unreadCount}</span>}
  </NavLink>;

  return <>
    <header className="mobile-topbar">
      <NavLink to="/projects" className="mobile-brand"><BrandMark size={30} className="brand-icon" /><span>SogaVKG</span></NavLink>
      <button className="mobile-menu-button" aria-label={mobileOpen ? '關閉導覽' : '開啟導覽'} aria-expanded={mobileOpen} onClick={() => setMobileOpen(!mobileOpen)}><Icon name={mobileOpen ? 'close' : 'menu'} /></button>
    </header>
    {mobileOpen && <button className="sidebar-backdrop" aria-label="關閉導覽" onClick={() => setMobileOpen(false)} />}
    <aside className={`sidebar ${collapsed ? 'collapsed' : ''} ${mobileOpen ? 'mobile-open' : ''}`} aria-label="全域導覽">
      <NavLink to="/projects" className="brand" title="SogaVKG 專案首頁" onClick={() => setMobileOpen(false)}>
        <BrandMark size={30} className="brand-icon" />{(!collapsed || mobileOpen) && <span className="brand-name">SogaVKG<span>知識工作空間</span></span>}
      </NavLink>
      <nav className="sidebar-nav">
        {sections.map((section) => <div className="sidebar-section" key={section.title}>
          {(!collapsed || mobileOpen) && <div className="sidebar-section-title">{section.title}</div>}
          {section.items.map(navLink)}
        </div>)}
        {user?.role === 'admin' && <div className="sidebar-section">
          {(!collapsed || mobileOpen) && <div className="sidebar-section-title">系統</div>}
          {navLink({ to: '/admin', label: '管理者控制台', icon: 'admin' })}
        </div>}
      </nav>
      <div className="sidebar-footer">
        <div className="sidebar-user"><span className="sidebar-avatar">{initials}</span>{(!collapsed || mobileOpen) && <span className="sidebar-user-info"><strong>{user?.display_name || user?.email}</strong><small>{user?.role === 'admin' ? '管理者' : '使用者'}</small></span>}</div>
        <ThemeToggle compact={collapsed && !mobileOpen} />
        <button className="sidebar-logout" onClick={logout} title="登出"><Icon name="logout" />{(!collapsed || mobileOpen) && <span>登出</span>}</button>
        <button className="sidebar-toggle" aria-label={collapsed ? '展開側欄' : '收合側欄'} title={collapsed ? '展開側欄' : '收合側欄'} onClick={() => setCollapsed(!collapsed)}><Icon name={collapsed ? 'expand' : 'collapse'} />{!collapsed && <span>收合選單</span>}</button>
      </div>
    </aside>
  </>;
}
