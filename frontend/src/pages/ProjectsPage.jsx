import { useRef, useState } from 'react';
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
  const pending = useRef(false);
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
      <div className="eyebrow">專案</div><h3><Link to={`/projects/${project.id}`}>{project.name}</Link></h3><p className="muted">{project.description || '尚未填寫用途說明'}</p>
      <div className="row-between"><small>{new Date(project.created_at).toLocaleDateString()} 建立</small><Link to={`/projects/${project.id}`}>開啟專案 →</Link></div>
    </article>)}</div> : <Empty title={search ? '沒有符合的專案' : '開始建立你的第一個專案'}>{search ? '試試其他搜尋字詞。' : '在上方填入名稱，即可建立獨立的資料工作空間。'}</Empty>)}
  </main>;
}
