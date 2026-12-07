import { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Empty, Loading, Notice, PageHeader, SearchField } from '../ui';
import { toast } from '../feedback';
import { request, useResource } from '../api';

const relativeFormat = new Intl.RelativeTimeFormat('zh-TW', { numeric: 'auto' });
function relativeTime(value) {
  const time = new Date(value).getTime();
  if (!Number.isFinite(time)) return '—';
  const minutes = Math.round((time - Date.now()) / 60000);
  if (Math.abs(minutes) < 60) return relativeFormat.format(minutes, 'minute');
  const hours = Math.round(minutes / 60);
  if (Math.abs(hours) < 24) return relativeFormat.format(hours, 'hour');
  const days = Math.round(hours / 24);
  if (Math.abs(days) < 30) return relativeFormat.format(days, 'day');
  return new Date(value).toLocaleDateString('zh-TW');
}

function GettingStarted({ onCreate, onSample, sampleBusy }) {
  const steps = [
    ['建立專案', '替一個主題建立專案，例如「校園資產」或「庫存管理」。'],
    ['連接資料', '上傳 Excel／CSV，或連接 Google 試算表、資料庫。'],
    ['開始查詢', '用知識圖譜瀏覽關係，或直接用中文向 AI 提問。'],
  ];
  return <section className="getting-started">
    <div><h3>三個步驟開始使用</h3><p className="muted">還沒有專案。照著以下步驟，大約十分鐘就能用自己的資料提問。</p></div>
    <ol>{steps.map(([title, detail], index) => <li key={title}><span className="getting-started-index" aria-hidden="true">{index + 1}</span><strong>{title}</strong><span>{detail}</span></li>)}</ol>
    <div className="actions"><button type="button" className="primary" onClick={onCreate}>＋ 建立第一個專案</button><button type="button" disabled={sampleBusy} onClick={onSample}>{sampleBusy ? '正在準備範例…' : '先用範例資料試試'}</button><Link className="button ghost" to="/guide">看使用教學</Link></div>
    <p className="getting-started-sample muted">範例是一份校園設備資料（設備、位置、借用與維修紀錄），已經設定好，可以直接看圖譜和問 AI。</p>
  </section>;
}

export default function ProjectsPage() {
  const { data, loading, error, reload } = useResource('/builder/projects');
  const [searchParams, setSearchParams] = useSearchParams();
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [search, setSearch] = useState('');
  const [creating, setCreating] = useState(false);
  const [createOpen, setCreateOpen] = useState(false);
  const [failure, setFailure] = useState('');
  const [openMenu, setOpenMenu] = useState('');
  const [deleteTarget, setDeleteTarget] = useState(null);
  const [deleteConfirmation, setDeleteConfirmation] = useState('');
  const [deleteFailure, setDeleteFailure] = useState('');
  const [deleting, setDeleting] = useState(false);
  const [scope, setScope] = useState('personal');
  const [shareProject, setShareProject] = useState(null);
  const [shareRole, setShareRole] = useState('viewer');
  const [shareTeamId, setShareTeamId] = useState('');
  const [shareEmail, setShareEmail] = useState('');
  const [shareError, setShareError] = useState('');
  const [shareMessage, setShareMessage] = useState('');
  const [shareBusy, setShareBusy] = useState(false);
  const pending = useRef(false);
  const menuRef = useRef(null);
  const navigate = useNavigate();
  const shareInfo = useResource(shareProject ? `/collaboration/projects/${encodeURIComponent(shareProject.id)}/shares` : null);
  async function create(event) {
    event.preventDefault();
    if (!name.trim() || pending.current) return;
    pending.current = true; setCreating(true); setFailure('');
    try {
      const project = await request('/builder/projects', { method: 'POST', body: JSON.stringify({ name: name.trim(), description: description.trim() || null }) });
      toast(`已建立「${project.name}」。`);
      navigate(`/projects/${project.id}?welcome=1`);
    } catch (e) { setFailure(e.message); } finally { setCreating(false); pending.current = false; }
  }
  const [sampleBusy, setSampleBusy] = useState(false);
  async function createSample() {
    if (pending.current) return;
    pending.current = true; setSampleBusy(true); setFailure('');
    try {
      const project = await request('/builder/sample-projects', { method: 'POST' });
      toast(`已建立範例專案「${project.name}」，可以直接探索。`);
      setCreateOpen(false);
      navigate(`/projects/${project.id}/graph`);
    } catch (e) { setFailure(e.message); } finally { setSampleBusy(false); pending.current = false; }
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

  useEffect(() => {
    const requestedId = searchParams.get('share_project');
    if (!requestedId || !data?.projects) return;
    const target = data.projects.find((item) => item.id === requestedId);
    if (target?.can_manage_sharing) {
      setScope(target.project_scope === 'personal' ? 'personal' : 'team');
      setShareProject(target);
      setShareRole('viewer');
      setShareError('');
      setShareMessage('');
      setShareTeamId('');
    } else {
      setFailure(target ? '你沒有管理此專案共享權限。' : '找不到此專案，或你已失去存取權。');
    }
    setSearchParams((current) => {
      const next = new URLSearchParams(current);
      next.delete('share_project');
      return next;
    }, { replace: true });
  }, [data, searchParams, setSearchParams]);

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
  async function shareWithTeam(event) {
    event.preventDefault(); if (!shareProject || !shareTeamId || shareBusy) return;
    setShareBusy(true); setShareError(''); setShareMessage('');
    try { await request(`/collaboration/projects/${shareProject.id}/teams`, { method: 'POST', body: JSON.stringify({ team_id: shareTeamId, role: shareRole }) }); setShareMessage('已分享給團隊。'); shareInfo.reload(); reload(); }
    catch (e) { setShareError(e.message); } finally { setShareBusy(false); }
  }
  async function shareWithUser(event) {
    event.preventDefault(); if (!shareProject || !shareEmail.trim() || shareBusy) return;
    setShareBusy(true); setShareError(''); setShareMessage('');
    try { await request(`/collaboration/projects/${shareProject.id}/users`, { method: 'POST', body: JSON.stringify({ email: shareEmail.trim(), role: shareRole }) }); setShareEmail(''); setShareMessage('已分享給使用者。'); shareInfo.reload(); reload(); }
    catch (e) { setShareError(e.message); } finally { setShareBusy(false); }
  }
  async function removeShare(kind, id) {
    if (!shareProject || shareBusy) return;
    setShareBusy(true); setShareError('');
    try { await request(`/collaboration/projects/${shareProject.id}/${kind}/${encodeURIComponent(id)}`, { method: 'DELETE' }); setShareMessage('已撤銷分享。'); shareInfo.reload(); reload(); }
    catch (e) { setShareError(e.message); } finally { setShareBusy(false); }
  }
  async function changeSharedUserRole(member, role) {
    setShareBusy(true); setShareError('');
    try { await request(`/collaboration/projects/${shareProject.id}/users/${encodeURIComponent(member.user_id)}`, { method: 'PATCH', body: JSON.stringify({ role }) }); shareInfo.reload(); }
    catch (e) { setShareError(e.message); } finally { setShareBusy(false); }
  }
  async function changeSharedTeamRole(team, role) {
    setShareBusy(true); setShareError('');
    try { await request(`/collaboration/projects/${shareProject.id}/teams/${encodeURIComponent(team.team_id)}`, { method: 'PATCH', body: JSON.stringify({ role }) }); shareInfo.reload(); reload(); }
    catch (e) { setShareError(e.message); } finally { setShareBusy(false); }
  }
  const projects = (data?.projects || []).filter((project) => (scope === 'personal' ? project.project_scope === 'personal' : project.project_scope !== 'personal') && `${project.name} ${project.description || ''}`.toLowerCase().includes(search.toLowerCase()));
  return <main className="page">
    <PageHeader title="知識專案" description="依你的資料與使用情境建立專案，連接來源、定義關係，再開始探索。" actions={<><Link className="button" to="/guide">使用教學</Link><button type="button" className="primary" onClick={() => { setFailure(''); setCreateOpen(true); }}>＋ 建立專案</button></>} />
    {createOpen && <div className="dialog project-create-dialog" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !creating) setCreateOpen(false); }}>
      <form className="project-create-panel" role="dialog" aria-modal="true" aria-labelledby="project-create-title" onSubmit={create} onKeyDown={(event) => { if (event.key === 'Escape' && !creating) setCreateOpen(false); }}>
        <div className="row-between"><h2 id="project-create-title">建立專案</h2><button type="button" className="icon-button" aria-label="關閉" disabled={creating} onClick={() => setCreateOpen(false)}>×</button></div>
        <p className="muted">專案用來整理同一個主題的資料，例如「校園資產」或「庫存管理」。建立後會帶你連接第一個資料來源。</p>
        <label>專案名稱<input autoFocus required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：校園資產管理" /></label>
        <label>用途說明（選填）<textarea rows={3} maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="這個專案要協助解答什麼問題？" /></label>
        <Notice error={failure} />
        <p className="project-create-sample">不確定從哪裡開始？<button type="button" className="link-button" disabled={creating || sampleBusy} onClick={createSample}>{sampleBusy ? '正在準備範例…' : '改用範例資料建立'}</button></p>
        <div className="actions project-create-actions"><button type="button" disabled={creating} onClick={() => setCreateOpen(false)}>取消</button><button className="primary" disabled={creating || !name.trim()} title={!name.trim() ? '請先輸入專案名稱' : undefined}>{creating ? '建立中…' : '建立並進入專案'}</button></div>
      </form>
    </div>}
    {!createOpen && <Notice error={failure} />}
    <div className="row-between project-list-toolbar" ><div><h2>專案</h2><div className="project-scope-tabs" role="group" aria-label="專案範圍"><button type="button" aria-pressed={scope === 'personal'} className={scope === 'personal' ? 'active' : ''} onClick={() => setScope('personal')}>個人 <span>{(data?.projects || []).filter((item) => item.project_scope === 'personal').length}</span></button><button type="button" aria-pressed={scope === 'team'} className={scope === 'team' ? 'active' : ''} onClick={() => setScope('team')}>團隊 <span>{(data?.projects || []).filter((item) => item.project_scope !== 'personal').length}</span></button></div></div><label className="project-list-search"><span className="visually-hidden">搜尋專案</span><SearchField label="搜尋專案" placeholder="搜尋名稱或說明" value={search} onChange={setSearch} /></label></div>
    <Notice error={error} onRetry={reload} />
    {loading ? <Loading /> : !error && (projects.length ? <div className="card-grid project-grid">{projects.map((project) => <article className="card project-card" key={project.id}>
      <div className="project-card-heading"><div className="eyebrow">{project.project_scope === 'personal' ? '個人專案' : project.access_teams?.length ? '團隊共享' : '直接分享給我'}</div><div className="project-card-tools">{(project.can_manage_sharing || project.can_delete) && <div className="project-actions" ref={openMenu === project.id ? menuRef : null}>
        <button type="button" className="project-more-button" aria-label={`專案「${project.name}」操作`} aria-haspopup="menu" aria-expanded={openMenu === project.id} onClick={() => setOpenMenu((current) => current === project.id ? '' : project.id)}><span aria-hidden="true">⋮</span></button>
        {openMenu === project.id && <div className="project-actions-menu" role="menu"><Link role="menuitem" to={`/projects/${project.id}`} onClick={() => setOpenMenu('')}>開啟專案</Link>{project.can_manage_sharing && <button type="button" role="menuitem" onClick={() => { setOpenMenu(''); setShareProject(project); setShareRole('viewer'); setShareError(''); setShareMessage(''); setShareTeamId(''); }}>共享與權限</button>}{project.can_delete && <button type="button" role="menuitem" className="danger" onClick={() => requestDelete(project)}>刪除專案</button>}</div>}
      </div>}</div></div><h3><Link to={`/projects/${project.id}`}>{project.name}</Link></h3><p className={project.description ? 'muted' : 'muted project-card-empty'}>{project.description || '尚未填寫用途說明'}</p>
      {(project.source_count !== undefined || project.entity_count !== undefined) && <dl className="project-card-stats">
        <div><dt>資料來源</dt><dd>{project.source_count ?? '—'}</dd></div>
        <div><dt>資料類型</dt><dd>{project.entity_count ?? '—'}</dd></div>
      </dl>}
      {project.project_scope !== 'personal' && <div className="project-access-meta"><span>權限：{{ manager: '管理者', editor: '編輯者', viewer: '檢視者', member: '編輯者' }[project.access_role] || '檢視者'}</span>{project.access_teams?.map((team) => <span key={team.id}>{team.name}</span>)}</div>}
      <div className="row-between project-card-footer"><small title={`建立於 ${new Date(project.created_at).toLocaleString()}`}>最後活動 {relativeTime(project.last_activity_at || project.updated_at || project.created_at)}</small><Link className="button ghost" to={`/projects/${project.id}`}>開啟 →</Link></div>
    </article>)}</div> : (search || scope === 'team' ? <Empty title={search ? '沒有符合的專案' : '目前沒有團隊共享專案'}>{search ? '試試其他搜尋字詞。' : '加入團隊或接受專案分享後，會顯示在這裡。'}</Empty> : <GettingStarted onSample={createSample} sampleBusy={sampleBusy} onCreate={() => { setFailure(''); setCreateOpen(true); }} />))}
    {shareProject && <div className="dialog project-share-dialog" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !shareBusy) setShareProject(null); }}><section role="dialog" aria-modal="true" aria-labelledby="project-share-title"><div className="row-between"><div><div className="eyebrow">專案權限</div><h2 id="project-share-title">分享「{shareProject.name}」</h2></div><button type="button" aria-label="關閉分享設定" disabled={shareBusy} onClick={() => setShareProject(null)}>×</button></div><p className="muted">團隊成員只會取得這個專案的權限；加入團隊不會自動開放其他專案。</p><Notice error={shareError || shareInfo.error} onRetry={shareInfo.reload} />{shareMessage && <p role="status" className="teams-feedback">{shareMessage}</p>}
      <form className="share-form" onSubmit={shareWithTeam}><label>分享給團隊<select required value={shareTeamId} onChange={(event) => setShareTeamId(event.target.value)}><option value="">選擇你加入的團隊</option>{shareInfo.data?.teams?.map((team) => <option key={team.id} value={team.id}>{team.name}</option>)}</select></label><label>權限<select value={shareRole} onChange={(event) => setShareRole(event.target.value)}><option value="viewer">檢視者：查看圖譜與 AI 查詢</option><option value="editor">編輯者：修改專案資料模型</option><option value="manager">管理者：管理成員與分享</option></select></label><button className="primary" disabled={shareBusy || !shareTeamId}>{shareBusy ? '儲存中…' : '分享給團隊'}</button></form>
      <form className="share-form" onSubmit={shareWithUser}><label>直接分享給已註冊使用者<input type="email" required value={shareEmail} onChange={(event) => setShareEmail(event.target.value)} placeholder="name@example.com" /></label><label>權限<select value={shareRole} onChange={(event) => setShareRole(event.target.value)}><option value="viewer">檢視者</option><option value="editor">編輯者</option><option value="manager">管理者</option></select></label><button disabled={shareBusy || !shareEmail.trim()}>直接分享</button></form>
      <div className="project-share-current"><h3>目前已分享</h3>{shareInfo.loading ? <Loading /> : <>{shareInfo.data?.shares?.teams?.map((team) => <div className="share-row" key={team.team_id}><span><strong>{team.name}</strong><small>團隊</small></span><div><select aria-label={`${team.name} 的專案權限`} value={team.role} onChange={(event) => changeSharedTeamRole(team, event.target.value)} disabled={shareBusy}><option value="viewer">檢視者</option><option value="editor">編輯者</option><option value="manager">管理者</option></select><button type="button" disabled={shareBusy} onClick={() => removeShare('teams', team.team_id)}>撤銷</button></div></div>)}{shareInfo.data?.shares?.users?.map((member) => <div className="share-row" key={member.user_id}><span><strong>{member.display_name}</strong><small>{member.email}</small></span><div><select aria-label={`${member.email} 的專案權限`} value={member.role === 'member' ? 'editor' : member.role} onChange={(event) => changeSharedUserRole(member, event.target.value)} disabled={shareBusy}><option value="viewer">檢視者</option><option value="editor">編輯者</option><option value="manager">管理者</option></select><button type="button" disabled={shareBusy} onClick={() => removeShare('users', member.user_id)}>撤銷</button></div></div>)}{!shareInfo.data?.shares?.teams?.length && !shareInfo.data?.shares?.users?.length && <p className="muted">目前沒有其他共享對象。</p>}</>}</div>
      <div className="actions"><button type="button" onClick={() => setShareProject(null)}>完成</button></div></section></div>}
    {deleteTarget && <div className="dialog project-delete-dialog" role="presentation" onMouseDown={(event) => { if (event.target === event.currentTarget && !deleting) setDeleteTarget(null); }}>
      <section role="dialog" aria-modal="true" aria-labelledby="project-delete-title" aria-describedby="project-delete-description" onKeyDown={(event) => { if (event.key === 'Escape' && !deleting) setDeleteTarget(null); }}>
        <div className="row-between"><div><div className="eyebrow">永久刪除</div><h2 id="project-delete-title">刪除「{deleteTarget.name}」？</h2></div><button type="button" aria-label="關閉刪除確認" disabled={deleting} onClick={() => setDeleteTarget(null)}>×</button></div>
        <p id="project-delete-description">此操作無法復原。系統會刪除這個專案的設定、對應設定、金鑰、流程紀錄、通知，以及已上傳至本系統的檔案。</p>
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
