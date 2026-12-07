import { useEffect, useMemo, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { request, useResource } from '../api';
import { Loading, Notice, PageHeader, ToastNotice } from '../ui';
import { useAuth } from '../auth';
import { confirmDialog } from '../feedback';

export default function TeamsPage() {
  const { user } = useAuth();
  const [params, setParams] = useSearchParams();
  const inviteToken = params.get('invite_token');
  const teams = useResource('/teams');
  const [selected, setSelected] = useState('');
  const detail = useResource(selected ? `/teams/${encodeURIComponent(selected)}` : null);
  const [name, setName] = useState('');
  const [description, setDescription] = useState('');
  const [emails, setEmails] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [message, setMessage] = useState('');
  const [invitationPreview, setInvitationPreview] = useState(null);
  const current = detail.data?.team;
  const canManage = current && ['owner', 'admin'].includes(current.member_role);
  const emailList = useMemo(() => emails.split(/[\n,;，；]+/).map((item) => item.trim()).filter(Boolean), [emails]);

  useEffect(() => {
    const first = teams.data?.teams?.[0]?.id;
    if (!selected && first) setSelected(first);
  }, [teams.data, selected]);

  useEffect(() => {
    if (params.get('invite_accepted') === '1') {
      setMessage('邀請已接受，你已加入團隊。');
      setParams((previous) => { previous.delete('invite_accepted'); return previous; }, { replace: true });
      teams.reload();
    }
  }, [params, setParams, teams.reload]);

  useEffect(() => {
    if (!inviteToken) { setInvitationPreview(null); return undefined; }
    let active = true;
    setBusy(true); setError('');
    request(`/teams/invitations/preview?token=${encodeURIComponent(inviteToken)}`)
      .then((result) => { if (active) setInvitationPreview(result); })
      .catch((reason) => { if (active) setError(reason.message); })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [inviteToken, teams.reload, setParams]);

  async function createTeam(event) {
    event.preventDefault(); if (busy || !name.trim()) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const result = await request('/teams', { method: 'POST', body: JSON.stringify({ name: name.trim(), description: description.trim() || null }) });
      setName(''); setDescription(''); setSelected(result.team.id); teams.reload(); setMessage('團隊已建立。');
    } catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  async function invite(event) {
    event.preventDefault(); if (!selected || !emailList.length || busy) return;
    setBusy(true); setError(''); setMessage('');
    try {
      const result = await request(`/teams/${encodeURIComponent(selected)}/invitations`, { method: 'POST', body: JSON.stringify({ emails: emailList }) });
      const sent = result.invitations?.length || 0; const skipped = result.skipped?.length || 0;
      setMessage(`已寄出 ${sent} 封邀請${skipped ? `，略過 ${skipped} 位已加入成員` : ''}。`);
      setEmails(''); detail.reload();
    } catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  async function acceptInvitation() {
    if (!inviteToken || busy) return;
    setBusy(true); setError('');
    try {
      const result = await request('/teams/invitations/accept', { method: 'POST', body: JSON.stringify({ token: inviteToken }) });
      setMessage(`已加入「${result.team?.name || '團隊'}」。`);
      setSelected(result.team?.id || ''); setInvitationPreview(null); teams.reload();
      setParams((previous) => { previous.delete('invite_token'); return previous; }, { replace: true });
    } catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  async function removeMember(member) {
    if (!(await confirmDialog({ title: `將 ${member.display_name || member.email} 移出團隊？`, message: '對方會立即失去透過這個團隊取得的專案權限。', confirmLabel: '移出團隊', danger: true }))) return;
    setBusy(true); setError('');
    try { await request(`/teams/${selected}/members/${member.user_id}`, { method: 'DELETE' }); detail.reload(); teams.reload(); setMessage('已移除團隊成員。'); }
    catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  async function changeMemberRole(member, role) {
    setBusy(true); setError('');
    try { await request(`/teams/${selected}/members/${member.user_id}`, { method: 'PATCH', body: JSON.stringify({ role }) }); detail.reload(); }
    catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  async function revokeInvitation(invitation) {
    setBusy(true); setError('');
    try { await request(`/teams/${selected}/invitations/${invitation.id}`, { method: 'DELETE' }); detail.reload(); setMessage(`已取消寄給 ${invitation.email} 的邀請。`); }
    catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  async function deleteTeam() {
    if (!current || current.member_role !== 'owner') return;
    if (!(await confirmDialog({ title: `刪除團隊「${current.name}」？`, message: '這個團隊的所有專案分享會一併撤銷，專案本身不會刪除。', confirmLabel: '刪除團隊', danger: true }))) return;
    setBusy(true); setError('');
    try { await request(`/teams/${selected}`, { method: 'DELETE' }); setSelected(''); teams.reload(); setMessage('團隊已刪除，相關專案分享已撤銷。'); }
    catch (reason) { setError(reason.message); } finally { setBusy(false); }
  }

  return <main className="page teams-page">
    <PageHeader title="團隊與共享" description="建立團隊、邀請成員，再由專案擁有者決定哪些專案可以共享。" />
    <Notice error={error || teams.error || detail.error} onRetry={() => { teams.reload(); detail.reload(); }} />
    <ToastNotice message={message} />
    {busy && inviteToken && <Loading text="正在確認團隊邀請…" />}
    {invitationPreview && <section className="card team-invitation-confirm"><div><span className="eyebrow">團隊邀請</span><h2>加入「{invitationPreview.team.name}」</h2><p>{invitationPreview.team.description || '邀請者希望與你共享專案。'} 邀請寄給 {invitationPreview.email}，到期日 {new Date(invitationPreview.expires_at).toLocaleDateString()}。</p></div><div className="actions"><button type="button" onClick={() => setParams((previous) => { previous.delete('invite_token'); return previous; }, { replace: true })}>稍後再說</button><button type="button" className="primary" disabled={busy} onClick={acceptInvitation}>接受並加入</button></div></section>}
    <div className="teams-layout">
      <aside className="card teams-list-card">
        <div className="row-between"><h2>我的團隊</h2><span className="muted">{teams.data?.teams?.length || 0}</span></div>
        {teams.loading ? <Loading /> : teams.data?.teams?.length ? <div className="teams-list">{teams.data.teams.map((team) => <button key={team.id} type="button" className={`team-list-item ${selected === team.id ? 'selected' : ''}`} onClick={() => { setSelected(team.id); setMessage(''); }}><strong>{team.name}</strong><span>{team.member_count} 位成員 · {team.member_role === 'owner' ? '擁有者' : team.member_role === 'admin' ? '管理者' : '成員'}</span></button>)}</div> : <p className="muted">你還沒有加入團隊。</p>}
        <form className="team-create-form" onSubmit={createTeam}>
          <h3>建立團隊</h3>
          <label>團隊名稱<input required maxLength={120} value={name} onChange={(event) => setName(event.target.value)} placeholder="例如：實驗室設備團隊" /></label>
          <label>說明（選填）<input maxLength={500} value={description} onChange={(event) => setDescription(event.target.value)} placeholder="團隊用途" /></label>
          <button className="primary" disabled={busy || !name.trim()}>{busy ? '處理中…' : '建立團隊'}</button>
        </form>
      </aside>
      <section className="card team-detail-card">
        {!current ? <div className="team-empty"><h2>建立或選擇團隊</h2><p>邀請成員後，就能把專案分享給整個團隊。</p></div> : <>
          <div className="team-detail-heading"><div><span className="eyebrow">團隊</span><h2>{current.name}</h2><p className="muted">{current.description || '尚未填寫說明'} · {current.member_count} 位成員</p></div>{current.member_role === 'owner' && <button type="button" className="danger" onClick={deleteTeam} disabled={busy}>刪除團隊</button>}</div>
          <div className="team-detail-grid">
            <section><div className="row-between"><h3>成員</h3>{canManage && <span className="muted">管理者可邀請或移除成員</span>}</div>
              {detail.loading ? <Loading /> : <div className="team-member-list">{detail.data?.members?.map((member) => <article className="team-member" key={member.user_id}><div><strong>{member.display_name}</strong><span>{member.email}</span></div><div className="team-member-controls"><span className="team-role-label">{member.role === 'owner' ? '擁有者' : member.role === 'admin' ? '管理者' : '成員'}</span>{canManage && member.role !== 'owner' && <><select aria-label={`${member.email} 的團隊角色`} value={member.role} onChange={(event) => changeMemberRole(member, event.target.value)} disabled={busy || current.member_role !== 'owner'}><option value="member">成員</option><option value="admin">管理者</option></select><button type="button" className="danger" onClick={() => removeMember(member)} disabled={busy}>移除</button></>}</div></article>)}</div>}
            </section>
            {canManage && <section className="team-invite-section"><h3>邀請成員</h3><p className="muted">可一次輸入多個電子郵件，以逗號或換行分隔。邀請連結 7 天內有效。</p><form onSubmit={invite}><label>電子郵件<textarea rows={4} value={emails} onChange={(event) => setEmails(event.target.value)} placeholder={'name@example.com\ncolleague@example.com'} /></label><button className="primary" disabled={busy || !emailList.length}>{busy ? '寄送中…' : `寄出 ${emailList.length || ''} 封邀請`}</button></form>
              <h3 className="team-subheading">待接受邀請</h3>{detail.data?.invitations?.length ? <ul className="team-invitation-list">{detail.data.invitations.map((invitation) => <li key={invitation.id}><span><strong>{invitation.email}</strong><small>到期：{new Date(invitation.expires_at).toLocaleDateString()}</small></span><button type="button" onClick={() => revokeInvitation(invitation)} disabled={busy}>取消</button></li>)}</ul> : <p className="muted">目前沒有待接受的邀請。</p>}</section>}
          </div>
        </>}
      </section>
    </div>
    {user?.role === 'admin' && <p className="muted teams-admin-note">平台管理者仍可在管理者控制台管理系統帳號；團隊角色只影響團隊及其共享專案。</p>}
  </main>;
}
