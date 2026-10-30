import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Loading, Notice, PageHeader } from '../ui';
import { useResource } from '../api';
import { suggestedQuestions } from '../modelInsights';

function ProjectExamples({ projectId }) {
  const { data, loading, error, reload } = useResource(`/builder/mappings?project_id=${projectId}`);
  if (loading) return <Loading />;
  if (error) return <Notice error={error} onRetry={reload} />;
  const questions = suggestedQuestions(data?.mappings);
  return questions.length ? <div className="actions">{questions.map((question) => <Link className="button" key={question} to={`/projects/${projectId}/ask?question=${encodeURIComponent(question)}`}>{question}</Link>)}</div> : <p className="muted">這個專案尚未設定資料模型，完成後會顯示對應的提問建議。</p>;
}
export default function UserGuidePage() {
  const projects = useResource('/builder/projects');
  const [selected, setSelected] = useState('');
  const projectId = selected || projects.data?.projects?.[0]?.id;
  return <main className="page"><PageHeader eyebrow="Getting started" title="使用教學" description="由你的資料定義領域。先連接來源，再建立共用模型，就能從圖譜與自然語言探索資料。" />
    <div className="card-grid">{[
      ['01', '建立專案', '為你的資料範圍命名。不同專案各自管理來源、流程、資料模型與版本。'],
      ['02', '連接結構化來源', '連接資料庫或試算表，選擇資料表，定義資料類型與欄位。'],
      ['03', '建立文件流程', '上傳文件、設定抽取欄位；可將抽取名稱對齊既有資料，再逐筆審核。核准後才加入模型。'],
      ['04', '設定資料關係', '資料關聯描述實際資料連結；概念對齊描述不同來源中的同一概念。'],
      ['05', '檢查與探索', '驗證模型並保存版本，在知識圖譜展開資料，或使用 AI 查詢。'],
    ].map(([number, title, description]) => <article className="card" key={number}><span className="eyebrow">{number}</span><h3>{title}</h3><p className="muted">{description}</p></article>)}</div>
    <section className="card"><h2>整理資料與匯入</h2><p className="muted">先依通用 SOP 設計表格中的資料類型、主鍵與外鍵，再到資料導入頁執行檢查、預覽及保存。兩份教學使用同一套鍵值規則。</p><div className="actions"><Link className="button" to="/guide/docs/table-design">通用資料表設計 SOP</Link><Link className="button" to="/guide/docs/data-import">資料導入 SOP</Link><Link className="button primary" to="/data-import">前往資料導入</Link></div></section>
    <section className="card"><h2>依專案模型試用提問</h2><p className="muted">建議問題從選定專案的資料類型與關係產生。帶有「請填入搜尋值」的問題，送出前請換成你的資料值。</p>
      <Notice error={projects.error} onRetry={projects.reload} />
      <label>選擇專案<select style={{ display: 'block', margin: '8px 0 20px', minWidth: 220 }} value={projectId || ''} onChange={(event) => setSelected(event.target.value)}><option value="" disabled>請選擇專案</option>{projects.data?.projects?.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}</select></label>
      {projectId ? <ProjectExamples key={projectId} projectId={projectId} /> : <Link className="button primary" to="/projects">建立第一個專案</Link>}
      {projectId && <p style={{ marginTop: 20 }}><Link className="button" to={`/projects/${projectId}/pipelines`}>開啟此專案的文件流程</Link></p>}
    </section>
  </main>;
}
