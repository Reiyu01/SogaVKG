import { Link, useOutletContext, useParams } from 'react-router-dom';
import { Badge, Empty, Loading, Notice, PageHeader } from '../ui';

export default function ProjectOverviewPage() {
  const { projectId } = useParams();
  const { data, error, reload, project } = useOutletContext();
  const base = `/projects/${projectId}`;
  const canEdit = Boolean(data?.project?.can_edit);
  const canManageSharing = Boolean(data?.project?.can_manage_sharing);
  if (!data) return <div className="page">
    {project && <PageHeader title={project.name} description={project.description} />}
    {error ? <Notice error={error} onRetry={reload} /> : <Loading text="正在載入專案概覽…" />}
  </div>;
  const tasks = [
    { title: '連接資料來源', detail: '加入資料庫或試算表，確認連線設定。', done: data.source_count > 0, path: '/sources', cta: '/build?tab=configure', action: '連接資料' },
    { title: '定義資料模型', detail: '命名資料類型、欄位與跨來源關係。', done: data.entity_count > 0, path: '/build', cta: '/build?tab=configure', action: '設定資料模型' },
    { title: '驗證並建立版本', detail: '檢查欄位與關係，保存可還原的版本快照。', done: data.draft_status === 'published', path: '/build?tab=publish', action: '檢查並發布' },
  ];
  const nextTask = tasks.find((item) => !item.done);
  return <div className="page">
    <PageHeader title={data.project.name} description={data.project.description || '在這裡掌握模型設定進度，接著開始圖譜探索或 AI 查詢。'} actions={<>{canManageSharing && <Link className="button" to={`/projects?share_project=${encodeURIComponent(projectId)}`}>共享與權限</Link>}<Link className="button" to={`${base}/graph`}>探索圖譜</Link><Link className="button primary" to={`${base}/ask`}>開始查詢</Link></>} />
    {canEdit && nextTask && <section className="next-step-banner" aria-labelledby="next-step-title">
      <span className="next-step-index" aria-hidden="true">{tasks.indexOf(nextTask) + 1}</span>
      <div><small>下一步 · 已完成 {tasks.filter((item) => item.done).length} / {tasks.length}</small><h2 id="next-step-title">{nextTask.title}</h2><p>{nextTask.detail}</p></div>
      <Link className="button primary" to={`${base}${nextTask.cta || nextTask.path}`}>{nextTask.action}</Link>
    </section>}
    <div className="metrics">{[['資料來源', data.source_count], ['資料類型', data.entity_count], ['資料關聯', data.relation_count], ['目前版本', data.latest_mapping_version ? `v${data.latest_mapping_version.version}` : '尚未發布']].map(([label, value]) => <div className="card metric" key={label}><span>{label}</span><strong>{value}</strong>{label === '目前版本' && data.draft_status !== 'published' && <Badge tone="warning">{data.draft_status === 'no_draft' ? '尚未設定資料模型' : '有未發布變更'}</Badge>}</div>)}</div>
    {canEdit ? <div className="card-grid">
      <section className="card"><div className="row-between"><h3>設定進度</h3><Badge>{tasks.filter((item) => item.done).length} / 3 完成</Badge></div><ol className="step-list">{tasks.map((task, i) => <li key={task.title}><span className="step-number">{task.done ? '✓' : i + 1}</span><div style={{ flex: 1 }}><Link to={`${base}${task.path}`}>{task.title}</Link><div className="muted">{task.detail}</div></div></li>)}</ol></section>
      <section className="card"><h3>模型的使用方式</h3><p className="muted">圖譜與 AI 查詢共用資料模型，並直接讀取啟用的來源。你可從任一資料領域建立 Entity 與關係。</p><Notice>目前查詢使用已儲存的模型；「發布」會保存版本快照。儲存變更後即可影響查詢。</Notice><Link to={`${base}/build?tab=relations`}>管理資料關係與概念對齊 →</Link></section>
    </div> : <section className="card"><h3>你可以查看和查詢這個專案</h3><p className="muted">目前是檢視者權限。你可以探索知識圖譜並使用 AI 查詢；若需要修改資料模型，請聯絡專案擁有者。</p><div className="actions"><Link className="button" to={`${base}/graph`}>探索圖譜</Link><Link className="button primary" to={`${base}/ask`}>開始查詢</Link></div></section>}
    {canEdit && <section className="card"><div className="row-between"><h3>最近發布</h3><Link to={`${base}/build?tab=versions`}>查看版本紀錄</Link></div>
      {data.builds?.length ? <div className="table-scroll"><table><thead><tr><th>狀態</th><th>發布時間</th><th>版本</th></tr></thead><tbody>{data.builds.map((job) => <tr key={job.id}><td><Badge tone={job.status === 'done' ? 'good' : 'warning'}>{job.status === 'done' ? '已完成' : job.status}</Badge></td><td>{new Date(job.started_at).toLocaleString()}</td><td>{job.result?.mapping_version ? `v${job.result.mapping_version}` : '—'}</td></tr>)}</tbody></table></div> : <Empty title="還沒有版本快照">完成資料模型後，可到「檢查與發布」建立第一個版本。</Empty>}
    </section>}
  </div>;
}
