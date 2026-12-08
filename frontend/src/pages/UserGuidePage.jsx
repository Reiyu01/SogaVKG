import { Link } from 'react-router-dom';
import { PageHeader } from '../ui';

const learningSteps = [
  {
    number: '01',
    title: '先整理資料表',
    description: '用穩定主鍵識別每筆資料，用外鍵描述資料之間的連結。',
    link: '/guide/docs/table-design',
    linkLabel: '閱讀資料表設計 SOP',
  },
  {
    number: '02',
    title: '檢查並導入資料',
    description: '連接資料庫、試算表、HTTP JSON API 或上傳檔案；可先看 AI 建議與修改前後預覽。',
    link: '/guide/docs/data-import-sop',
    linkLabel: '閱讀資料導入完整 SOP',
  },
  {
    number: '03',
    title: '建立資料模型',
    description: '確認資料類型、欄位顯示名稱及來源之間的關係，再驗證對應設定。',
    link: '/projects',
    linkLabel: '前往專案建置',
  },
  {
    number: '04',
    title: '發布並探索',
    description: '發布模型後，到圖譜查看實體與關係，或用 AI 查詢專案資料。',
    link: '/projects',
    linkLabel: '查看專案列表',
  },
];

const resources = [
  {
    category: '資料設計',
    title: '通用資料表設計 SOP',
    description: '主鍵、外鍵、資料表拆分與欄位命名原則。',
    to: '/guide/docs/table-design',
  },
  {
    category: '資料導入',
    title: '資料導入完整操作 SOP',
    description: '從批次選來源、AI 建議與修改，到對應設定、發布和檢查圖譜。',
    to: '/guide/docs/data-import-sop',
  },
  {
    category: '資料導入',
    title: 'AI 整理建議與預覽',
    description: '了解分析內容、預覽限制，以及修改外部來源的方式。',
    to: '/guide/docs/data-import',
  },
  {
    category: 'API 整合',
    title: 'Auto-build API 教學',
    description: '用 API 傳入資料來源，自動分析並建立對應設定。',
    to: '/guide/docs/auto-build-api',
  },
  {
    category: 'API 整合',
    title: 'HTTP JSON API 來源教學',
    description: '設定 HTTPS GET 端點、API 憑證、JSON 資料列路徑與分頁。',
    to: '/guide/docs/http-json-api',
  },
  {
    category: 'AI 查詢',
    title: 'AI 查詢與資料結構導覽',
    description: '設定資料類型描述，了解 AI 如何定位資料表結構與使用語意搜尋。',
    to: '/guide/docs/schema-navigation',
  },
];

export default function UserGuidePage() {
  return <main className="page user-guide-page">
    <PageHeader
      eyebrow="使用教學"
      title="從資料來源到可探索的圖譜"
      description="依序整理資料、建立模型並發布。你可以從網頁操作，也可以透過 Auto-build API 自動建置。"
      actions={<Link className="button primary" to="/data-import">開始資料導入</Link>}
    />

    <section className="guide-overview" aria-labelledby="guide-overview-title">
      <div className="guide-overview-copy">
        <span className="guide-kicker">建置流程</span>
        <h2 id="guide-overview-title">四個步驟，完成一個可查詢的資料模型</h2>
        <p>先確定資料如何識別與連結，再選擇手動建置或 API 自動建置。設定完成後，圖譜與 AI 查詢會使用同一份對應設定。</p>
      </div>
      <div className="guide-flow" aria-label="整理資料、匯入來源、建立模型、發布探索">
        {learningSteps.map((step, index) => <div className="guide-flow-step" key={step.number}>
          <span>{step.number}</span>
          <strong>{step.title}</strong>
          {index < learningSteps.length - 1 && <i aria-hidden="true" />}
        </div>)}
      </div>
    </section>

    <div className="guide-main-grid">
      <section className="guide-journey" aria-labelledby="guide-journey-title">
        <div className="guide-section-heading">
          <div><span className="guide-kicker">操作路徑</span><h2 id="guide-journey-title">建置一個專案</h2></div>
          <Link to="/projects">開啟專案列表</Link>
        </div>
        <ol className="guide-steps-list">
          {learningSteps.map((step) => <li className="guide-step" key={step.number}>
            <span className="guide-step-number" aria-hidden="true">{step.number}</span>
            <div className="guide-step-content">
              <h3>{step.title}</h3>
              <p>{step.description}</p>
              <Link to={step.link}>{step.linkLabel}<span aria-hidden="true"> →</span></Link>
            </div>
          </li>)}
        </ol>
      </section>

      <aside className="guide-resources" aria-labelledby="guide-resources-title">
        <div className="guide-section-heading">
          <div><span className="guide-kicker">參考文件</span><h2 id="guide-resources-title">依任務查看</h2></div>
        </div>
        <nav className="guide-resource-list" aria-label="使用教學文件">
          {resources.map((resource) => <Link className="guide-resource" to={resource.to} key={resource.to}>
            <span className="guide-resource-category">{resource.category}</span>
            <strong>{resource.title}</strong>
            <span className="guide-resource-description">{resource.description}</span>
            <span className="guide-resource-arrow" aria-hidden="true">→</span>
          </Link>)}
        </nav>
        <div className="guide-note">
          <strong>資料關係與概念對齊不同</strong>
          <p>資料關係連接實際資料列；概念對齊則表示不同來源的資料類型指向同一個領域概念。</p>
        </div>
      </aside>
    </div>

    <section className="guide-glossary" aria-labelledby="guide-glossary-title">
      <div className="guide-section-heading"><div><span className="guide-kicker">名詞說明</span><h2 id="guide-glossary-title">介面上常見的詞</h2></div></div>
      <dl>
        {glossary.map(([term, english, meaning]) => <div key={term}>
          <dt>{term}{english && <small lang="en">{english}</small>}</dt>
          <dd>{meaning}</dd>
        </div>)}
      </dl>
    </section>
  </main>;
}

const glossary = [
  ['資料來源', 'Source', '存放原始資料的地方，例如 SQLite 檔、PostgreSQL 資料庫、Google 試算表或 API。系統只讀取，不會改動原始資料。'],
  ['資料類型', 'Entity', '一種事物，例如「學生」、「設備」、「借閱紀錄」。通常對應來源中的一張資料表。'],
  ['欄位', 'Property', '資料類型的一項資訊，例如學生的姓名、學號。'],
  ['對應設定', 'Mapping', '說明資料類型從哪張資料表、哪些欄位而來的設定。圖譜和 AI 查詢都依照它讀取資料。'],
  ['資料表結構', 'Schema', '資料庫裡有哪些資料表、每張表有哪些欄位與型別。'],
  ['主鍵', 'Primary Key', '能唯一識別每一筆資料的欄位，例如學號。沒有主鍵，系統就無法穩定地連結資料。'],
  ['資料關係', 'Relation', '兩種資料類型之間的連結，例如「借閱紀錄」屬於某位「學生」。'],
  ['概念對齊', 'Identity Mapping', '把不同來源中代表同一件事的資料類型標記為同一概念，例如教務系統和圖書館系統裡的「學生」。'],
  ['發布', 'Publish', '把目前的資料模型存成一個版本。圖譜和 AI 查詢會使用最新發布的版本。'],
];
