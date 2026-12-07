import { useState } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { request, useResource } from '../api';
import { useAuth } from '../auth';
import { Loading, Notice, PageHeader } from '../ui';
import { BrandMark } from '../Brand';
import ThemeToggle from '../ThemeToggle';

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const invitationToken = new URLSearchParams(location.search).get('invite_token') || '';
  const [registering, setRegistering] = useState(Boolean(invitationToken));
  const [email, setEmail] = useState(''); const [name, setName] = useState(''); const [password, setPassword] = useState('');
  const [error, setError] = useState(''); const [busy, setBusy] = useState(false);
  async function submit(event) {
    event.preventDefault(); setError(''); setBusy(true);
    try {
      await login({ email, password, display_name: name, ...(registering && invitationToken ? { invitation_token: invitationToken } : {}) }, registering);
      if (invitationToken && registering) navigate('/teams?invite_accepted=1', { replace: true });
      else if (invitationToken) navigate(`/teams?invite_token=${encodeURIComponent(invitationToken)}`, { replace: true });
      else navigate('/projects', { replace: true });
    }
    catch (e) { setError(e.message); } finally { setBusy(false); }
  }
  return <main className="login-shell">
    <section className="login-intro" aria-label="關於 SogaVKG">
      <div className="login-brand"><BrandMark size={40} /><span>SogaVKG<small>知識工作空間</small></span></div>
      <h2>把分散的資料，<br />整理成看得懂的知識。</h2>
      <p>連接學校或公司現有的資料表，不用寫程式就能建立知識圖譜，並用中文直接提問。</p>
      <ul className="login-features">
        <li><strong>連接既有資料</strong><span>SQLite、PostgreSQL、Google 試算表與 HTTP API，資料保留在原處。</span></li>
        <li><strong>看見資料之間的關係</strong><span>在知識圖譜中展開、搜尋與追蹤每一筆資料的來源。</span></li>
        <li><strong>用中文問問題</strong><span>AI 查詢會附上答案的資料來源，方便核對。</span></li>
      </ul>
    </section>
    <section className="login-panel">
      <div className="login-panel-inner">
        <h1>{registering ? '建立使用者帳號' : '登入工作空間'}</h1>
        <p className="muted">{invitationToken ? '你收到團隊邀請。請使用受邀的電子郵件登入，或建立該電子郵件的帳號。' : '專案與資料保存在貴單位部署的伺服器上。'}</p>
        <form className="auth-form" onSubmit={submit}>
          {registering && <label>顯示名稱<input required maxLength={100} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} /></label>}
          <label>電子郵件<input required type="email" autoComplete="username" inputMode="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label>
          <label>密碼<input required type="password" minLength={12} autoComplete={registering ? 'new-password' : 'current-password'} value={password} onChange={(e) => setPassword(e.target.value)} aria-describedby="password-hint" /><small id="password-hint">至少 12 個字元</small></label>
          <Notice error={error} />
          <button className="primary login-submit" disabled={busy}>{busy ? '處理中…' : registering ? '註冊並登入' : '登入'}</button>
          <p className="login-switch">{registering ? '已經有帳號了？' : '還沒有帳號？'}<button type="button" className="link-button" onClick={() => { setRegistering(!registering); setError(''); }}>{registering ? '改為登入' : '建立帳號'}</button></p>
        </form>
      </div>
      <div className="login-footer"><ThemeToggle /></div>
    </section>
  </main>;
}

export function AdminPage() {
  const { user } = useAuth();
  const { data, loading, error, reload } = useResource('/auth/admin/users');
  const projects = useResource('/builder/projects');
  const [email, setEmail] = useState(''); const [projectId, setProjectId] = useState(''); const [message, setMessage] = useState('');
  const [actionError, setActionError] = useState('');
  async function update(target, patch) { setActionError(''); try { await request(`/auth/admin/users/${target.id}`, { method: 'PATCH', body: JSON.stringify(patch) }); reload(); } catch (e) { setActionError(e.message); } }
  async function resetPassword(target) {
    const password = window.prompt(`請為 ${target.email} 設定至少 12 字元的新密碼：`);
    if (!password) return;
    setActionError('');
    try { await request(`/auth/admin/users/${target.id}/password`, { method: 'PUT', body: JSON.stringify({ password }) }); setMessage(`已重設 ${target.email} 的密碼，原有登入工作階段已撤銷。`); }
    catch (e) { setActionError(e.message); }
  }
  async function assign(event) {
    event.preventDefault(); setMessage('');
    try { await request(`/auth/admin/projects/${projectId}/members`, { method: 'POST', body: JSON.stringify({ email, role: 'owner' }) }); setMessage('已授予專案擁有者權限。'); setEmail(''); }
    catch (e) { setMessage(e.message); }
  }
  if (user?.role !== 'admin') return <main className="page"><Notice error="此頁面僅供管理者使用。" /></main>;
  return <main className="page"><PageHeader title="管理者控制台" description="管理帳號狀態、管理者角色，以及使用者可存取的專案。" />
    <section className="card"><h3>使用者</h3><Notice error={error || actionError} onRetry={reload} />{loading ? <Loading /> : <div style={{ overflowX: 'auto' }}><table><thead><tr><th>帳號</th><th>角色</th><th>狀態</th><th>操作</th></tr></thead><tbody>{data?.users.map((item) => <tr key={item.id}><td>{item.display_name}<br /><small>{item.email}</small></td><td><select value={item.role} disabled={item.id === user.id} onChange={(e) => update(item, { role: e.target.value })}><option value="user">使用者</option><option value="admin">管理者</option></select></td><td>{item.active ? '啟用' : '停用'}</td><td><div className="actions"><button disabled={item.id === user.id} onClick={() => update(item, { active: !item.active })}>{item.active ? '停用帳號' : '重新啟用'}</button><button onClick={() => resetPassword(item)}>重設密碼</button></div></td></tr>)}</tbody></table></div>}</section>
    <form className="card" onSubmit={assign}><h3>指派專案擁有者</h3><p className="muted">可將既有專案交給使用者管理；使用者必須先完成註冊。</p><div className="form-grid"><label>專案<select required value={projectId} onChange={(e) => setProjectId(e.target.value)}><option value="">選擇專案</option>{projects.data?.projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label><label>使用者 Email<input required type="email" value={email} onChange={(e) => setEmail(e.target.value)} /></label></div><div className="actions"><button className="primary">指派</button><Notice>{message}</Notice></div></form>
  </main>;
}
