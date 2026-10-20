import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiUrl } from '../config';

const examples = [
  {
    title: '跨來源查詢',
    question: '找出名稱為「高階光達感測器」的資產，並查詢這些資產對應的維護工單。',
    description: '先從資產來源找出對應資料，再沿已發布的關聯規則查詢另一個來源。',
  },
  {
    title: '維護狀況整理',
    question: '目前有哪些 critical 且尚未結案的維護工單？',
    description: '查詢工單狀態與優先級，適合確認來源欄位映射是否正確。',
  },
];

export default function UserGuidePage() {
  const [projects, setProjects] = useState([]);
  const [projectId, setProjectId] = useState('');
  const navigate = useNavigate();

  useEffect(() => {
    fetch(apiUrl('/builder/projects'))
      .then(async (response) => {
        if (!response.ok) throw new Error('無法讀取專案列表');
        return response.json();
      })
      .then((data) => {
        const items = data.projects || [];
        setProjects(items);
        setProjectId(items[0]?.id || '');
      })
      .catch(() => setProjects([]));
  }, []);

  const openExample = (question) => {
    if (!projectId) return;
    navigate(`/projects/${projectId}/ask?question=${encodeURIComponent(question)}`);
  };

  return <div style={{ flex: 1, minWidth: 0, overflowY: 'auto', padding: '32px 40px', color: '#344054' }}>
    <h2 style={{ marginTop: 0 }}>使用教學</h2>
    <p style={{ color: '#667085', lineHeight: 1.6 }}>依序建立專案、連接資料來源並確認資料模型，之後即可在專案內用自然語言查詢。跨來源查詢需要先設定並發布對應的關聯規則。</p>

    <ol style={{ paddingLeft: 22, lineHeight: 1.9 }}>
      <li><strong>建立或選擇專案：</strong>每個專案各自保存來源、Mapping 與關聯規則。</li>
      <li><strong>設定資料：</strong>在專案上方選單開啟「資料來源」和「資料模型」，確認 Entity、欄位及關聯。</li>
      <li><strong>設定資料關係：</strong>在 Mapping 的「資料關係」中設定來源鍵與目標鍵；發布時系統會檢查目標鍵唯一性，AI 查詢與圖譜共用這份關係。</li>
      <li><strong>開始查詢：</strong>進入專案的「AI 檢索」，查看答案及每一步的來源、筆數和關聯依據。</li>
    </ol>

    <div style={{ marginTop: 28, padding: 18, border: '1px solid #e5e7eb', borderRadius: 10, maxWidth: 760 }}>
      <h3 style={{ margin: '0 0 8px' }}>試用範例問題</h3>
      <p style={{ marginTop: 0, color: '#667085', fontSize: 13 }}>先選擇要操作的專案；點選範例會帶到該專案的 AI 檢索頁並填入問題。</p>
      <label style={{ display: 'block', marginBottom: 14, fontSize: 13 }}>
        專案
        <select value={projectId} onChange={(event) => setProjectId(event.target.value)} style={{ display: 'block', width: '100%', marginTop: 6, padding: 9, border: '1px solid #d0d5dd', borderRadius: 7 }}>
          <option value="">請先建立專案</option>
          {projects.map((project) => <option key={project.id} value={project.id}>{project.name}</option>)}
        </select>
      </label>
      <div style={{ display: 'grid', gap: 10 }}>
        {examples.map((example) => <button key={example.title} type="button" disabled={!projectId} onClick={() => openExample(example.question)} style={{ textAlign: 'left', padding: 12, border: '1px solid #e5e7eb', borderRadius: 8, background: projectId ? '#fff' : '#f9fafb', cursor: projectId ? 'pointer' : 'not-allowed', color: '#344054' }}>
          <strong>{example.title}</strong>
          <div style={{ marginTop: 5 }}>{example.question}</div>
          <div style={{ marginTop: 4, color: '#667085', fontSize: 12 }}>{example.description}</div>
        </button>)}
      </div>
      {!projects.length && <p style={{ marginBottom: 0, color: '#8a5b00', fontSize: 13 }}>尚無專案，請先到「專案列表」頁建立專案。</p>}
    </div>
  </div>;
}
