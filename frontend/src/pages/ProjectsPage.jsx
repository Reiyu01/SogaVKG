import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { Empty, Loading, Notice, PageHeader } from '../ui';
import { request, useResource } from '../api';

export default function ProjectsPage() {
  const { data, loading, error, reload } = useResource('/builder/projects');
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [search, setSearch] = useState('');
  const [creating, setCreating] = useState(false);
  const [failure, setFailure] = useState('');
  const [openMenu, setOpenMenu] = useState('');
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleteConfirmation, setDeleteConfirmation] = useState('');
  const [deleteFailure, setDeleteFailure] = useState('');
  const [deleting, setDeleting] = useState(false);
  const pending = useRef(false);
  const menuRef = useRef(null);
  const navigate = useNavigate();
  async function create(event) {
    event.preventDefault();
    if (!name.trim() || pending.current) return;
    pending.current = true; setCreating(true); setFailure('');
    try {
      const project = await request('/builder/projects', { method: 'POST', body: JSON.stringify({ name: name.trim(), description: description.trim() || null }) });
      navigate(`/projects/${project.id}`);
    } catch (e) { setFailure(e.message); } finally { setCreating(false); pending.current = false; }
  }
  useEffect(() => {
    if (!openMenu) return undefined;
    const closeOnOutsideClick = (event) => {
      if (!menuRef.current?.contains(event.target)) setOpenMenu('');
    };
    const closeOnEscape = (event) => { if (event.key === 'Escape') setOpenMenu(''); };
    document.addEventListener('pointerdown', closeOnOutsideClick);
    document.addEventListener('keydown', closeOnEscape);
    return () => {
      document.removeEventListener('pointerdown', closeOnOutsideClick);
      document.removeEventListener('keydown', closeOnEscape);
    };
  }, [openMenu]);

  function requestDelete(project) {
    setOpenMenu(''); setDeleteTarget(project); setDeleteConfirmation(''); setDeleteFailure('');
  }
  async function deleteProject(event) {
    event.preventDefault();
    if (!deleteTarget || deleteConfirmation !== deleteTarget.name || deleting) return;
    setDeleting(true); setDeleteFailure('');
    try {
      await request(`/builder/projects/${encodeURIComponent(deleteTarget.id)}`, { method: 'DELETE' });
      try {
        sessionStorage.removeItem(`sogavkg:graph-view:${deleteTarget.id}`);
        sessionStorage.removeItem(`sogavkg:builder-draft:${deleteTarget.id}`);
      } catch { /* Browser storage is optional. */ }
      window.dispatchEvent(new Event('project-updated'));
      setDeleteTarget(null);
      reload();
      if (window.location.pathname.startsWith(`/projects/${deleteTarget.id}`)) navigate('/projects');
    } catch (e) { setDeleteFailure(e.message); } finally { setDeleting(false); }
  }
  const projects = (data?.projects || []).filter((project) => `${project.name} ${project.description || ''}`.toLowerCase().includes(search.toLowerCase()));
  return <main className="page">
    <PageHeader eyebrow="Workspace" title="知識專案" description="依你的資料與使用情境建立專案，連接來源、定義關係，再開始探索。" actions={<Link className="button" to="/guide">查看使用教學</Link>} />
    <form className="card" onSubmit={create}>
      <h3>建立專案</h3><div className="form-grid">
        <label>專案名稱<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="輸入專案名稱" /></label>
        <label>用途說明（選填）<input maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="這個專案要協助解答什麼問題？" /></label>
      </div><div className="actions" style={{ marginTop: 16 }}><button className="primary" disabled={creating || !name.trim()}>{creating ? '建立中…' : '建立並進入專案'}</button><small>以空白模型開始，之後可套用範本。</small></div>
      <Notice error={failure} />
    </form>
    <div className="row-between project-list-toolbar" style={{ marginTop: 28 }}><h2>我的專案 <small>({data?.projects?.length ?? 0})</small></h2><label className="project-list-search"><span className="visually-hidden">搜尋專案</span><input type="search" placeholder="搜尋名稱或說明" value={search} onChange={(event) => setSearch(event.target.value)} /></label></div>
    <Notice error={error} onRetry={reload} />
    {loading ? <Loading /> : !error && (projects.length ? <div className="card-grid project-grid">{projects.map((project) => <article className="card project-card" key={project.id}>
      <div className="project-card-heading"><div className="eyebrow">專案</div>{project.can_delete && <div className="project-actions" ref={openMenu === project.id ? menuRef : null}>
        <button type="button" className="project-more-button" aria-label={`專案「${project.name}」操作`} aria-haspopup="menu" aria-expanded={openMenu === project.id} onClick={() => setOpenMenu((current) => current === project.id ? '' : project.id)}><span aria-hidden="true">⋮</span></button>
        {openMenu === project.id && <div className="project-actions-menu" role="menu"><Link role="menuitem" to={`/projects/${project.id}`} onClick={() => setOpenMenu('')}>開啟專案</Link><button type="button" role="menuitem" className="danger" onClick={() => requestDelete(project)}>刪除專案</button></div>}
      </div>}</div><h3><Link to={`/projects/${project.id}`}>{project.name}</Link></h3><p className="muted">{project.description || '尚未填寫用途說明'}</p>
      <div className="row-between"><small>{new Date(project.created_at).toLocaleDateString()} 建立</small><Link to={`/projects/${project.id}`}>開啟專案 →</Link></div>
    </article>)}</div> : <Empty title={search ? '沒有符合的專案' : '開始建立你的第一個專案'}>{search ? '試試其他搜尋字詞。' : '在上方填入名稱，即可建立獨立的資料工作空間。'}</Empty>)}
    {deleteTarget && <div className="dialog project-delete-dialog" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !deleting) setDeleteTarget(null); }}>
      <section role="dialog" aria-modal="true" aria-labelledby="project-delete-title" aria-describedby="project-delete-description" onKeyDown={(event) => { if (event.key === 'Escape' && !deleting) setDeleteTarget(null); }}>
        <div className="row-between"><div><div className="eyebrow">永久刪除</div><h2 id="project-delete-title">刪除「{deleteTarget.name}」？</h2></div><button type="button" aria-label="關閉刪除確認" disabled={deleting} onClick={() => setDeleteTarget(null)}>×</button></div>
        <p id="project-delete-description">此操作無法復原。系統會刪除這個專案的設定、Mapping、金鑰、流程紀錄、通知，以及已上傳至本系統的檔案。</p>
        <div className="project-delete-notice"><strong>不會刪除外部來源資料</strong><span>Google 試算表、PostgreSQL 或 SQLite 中的原始資料不會被修改。已分享給其他專案或使用者的共用資源也會保留。</span></div>
        <form onSubmit={deleteProject}>
          <label>輸入專案名稱以確認<input autoFocus autoComplete="off" value={deleteConfirmation} onChange={(event) => setDeleteConfirmation(event.target.value)} placeholder={deleteTarget.name} /></label>
          {deleteFailure && <p className="project-delete-error" role="alert">{deleteFailure}</p>}
          <div className="actions project-delete-actions"><button type="button" disabled={deleting} onClick={() => setDeleteTarget(null)}>取消</button><button type="submit" className="primary danger-fill" disabled={deleting || deleteConfirmation !== deleteTarget.name}>{deleting ? '刪除中…' : '永久刪除專案'}</button></div>
        </form>
      </section>
    </div>}
  </main>;
}
