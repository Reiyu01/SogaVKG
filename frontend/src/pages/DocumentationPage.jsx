import { useEffect, useMemo, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Loading, Notice, PageHeader } from '../ui';

const documents = {
  'data-import-sop': { title: '資料導入完整操作 SOP', description: '從批次選來源、查看建議，到修改資料、建立 Mapping 和發布。', file: 'DATA_IMPORT_SOP.md' },
  'table-design': { title: '通用資料表設計 SOP', description: '主鍵、外鍵、欄位與資料表的通用設計方式。', file: 'DATA_TABLE_DESIGN_SOP.md' },
  'data-import': { title: '資料導入教學', description: '從選擇來源、AI 檢查到預覽並進入 Mapping。', file: 'DATA_IMPORT_TUTORIAL.md' },
  'auto-build-api': { title: 'Auto-build API 使用教學', description: '使用專案 API Key 導入來源、自動分析資料並發布 Mapping。', file: 'AUTO_BUILD_API_TUTORIAL.md' },
  'http-json-api': { title: 'HTTP JSON API 來源教學', description: '從連線、JSON 設定與 Mapping，到圖譜分批載入和 AI 查詢的完整範例。', file: 'HTTP_JSON_API_SOURCE_TUTORIAL.md' },
  'schema-navigation': { title: 'AI 查詢與 Schema 導航', description: '了解資料類型描述、查詢前檢索與 Embedding 設定。', file: 'SCHEMA_NAVIGATION_TUTORIAL.md' },
};

function headingId(value, index) {
  const latin = value.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '');
  return `${latin || 'section'}-${index + 1}`;
}

function inline(text, keyPrefix) {
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
  const pieces = String(text).split(pattern);
  return pieces.map((piece, index) => {
    const key = `${keyPrefix}-${index}`;
    if (piece.startsWith('**') && piece.endsWith('**')) return <strong key={key}>{piece.slice(2, -2)}</strong>;
    if (piece.startsWith('`') && piece.endsWith('`')) return <code key={key}>{piece.slice(1, -1)}</code>;
    const link = piece.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
    if (link) {
      const [, label, rawHref] = link;
      const internalDocuments = { 'DATA_IMPORT_SOP.md': '/guide/docs/data-import-sop', 'DATA_TABLE_DESIGN_SOP.md': '/guide/docs/table-design', 'DATA_IMPORT_TUTORIAL.md': '/guide/docs/data-import', 'AUTO_BUILD_API_TUTORIAL.md': '/guide/docs/auto-build-api', 'HTTP_JSON_API_SOURCE_TUTORIAL.md': '/guide/docs/http-json-api', 'SCHEMA_NAVIGATION_TUTORIAL.md': '/guide/docs/schema-navigation' };
      const href = internalDocuments[rawHref] || (/^https?:\/\//i.test(rawHref) || rawHref.startsWith('/') ? rawHref : `/docs/${rawHref}`);
      const external = /^https?:\/\//i.test(href);
      return <a key={key} href={href} target={external ? '_blank' : undefined} rel={external ? 'noreferrer' : undefined}>{label}</a>;
    }
    return piece;
  });
}

function cells(line) {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim());
}

function Markdown({ source }) {
  const blocks = useMemo(() => {
    const lines = source.replace(/^\uFEFF/, '').replace(/\r\n/g, '\n').split('\n');
    const result = [];
    let index = 0;
    while (index < lines.length) {
      const line = lines[index].trim();
      if (!line) { index += 1; continue; }
      if (line.startsWith('```')) {
        const code = [];
        index += 1;
        while (index < lines.length && !lines[index].trim().startsWith('```')) code.push(lines[index++]);
        index += 1;
        result.push({ type: 'code', value: code.join('\n') });
        continue;
      }
      const heading = line.match(/^(#{1,3})\s+(.+)$/);
      if (heading) {
        result.push({ type: `h${heading[1].length}`, value: heading[2], id: headingId(heading[2], result.length) });
        index += 1;
        continue;
      }
      if (/^---+$/.test(line)) { result.push({ type: 'rule' }); index += 1; continue; }
      if (line.startsWith('>')) {
        const quote = [];
        while (index < lines.length && lines[index].trim().startsWith('>')) quote.push(lines[index++].trim().replace(/^>\s?/, ''));
        result.push({ type: 'quote', value: quote.join(' ') });
        continue;
      }
      if (line.includes('|') && index + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[index + 1])) {
        const headers = cells(lines[index]);
        index += 2;
        const rows = [];
        while (index < lines.length && lines[index].includes('|') && lines[index].trim()) rows.push(cells(lines[index++]));
        result.push({ type: 'table', headers, rows });
        continue;
      }
      const isNumbered = /^\d+[.)]\s+/.test(line);
      const isBullet = /^[-*+]\s+/.test(line);
      if (isNumbered || isBullet) {
        const ordered = isNumbered;
        const items = [];
        while (index < lines.length) {
          const item = lines[index].trim().match(ordered ? /^\d+[.)]\s+(.+)$/ : /^[-*+]\s+(.+)$/);
          if (!item) break;
          items.push(item[1]);
          index += 1;
        }
        result.push({ type: ordered ? 'ol' : 'ul', items });
        continue;
      }
      const paragraph = [line];
      index += 1;
      while (index < lines.length && lines[index].trim() && !/^(#{1,3})\s|^```|^>\s?|^---+$|^\d+[.)]\s+|^[-*+]\s+/.test(lines[index].trim())) {
        if (lines[index].includes('|') && index + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[index + 1])) break;
        paragraph.push(lines[index].trim());
        index += 1;
      }
      result.push({ type: 'p', value: paragraph.join(' ') });
    }
    return result;
  }, [source]);

  const headings = blocks.filter((block) => block.type === 'h2' || block.type === 'h3');
  return <div className={`guide-document-layout${headings.length > 1 ? ' has-toc' : ''}`}>
    {headings.length > 1 && <nav className="guide-document-toc" aria-label="本頁章節">
      <strong>本頁內容</strong>
      <ul>{headings.map((heading) => <li className={heading.type === 'h3' ? 'nested' : ''} key={heading.id}><a href={`#${heading.id}`}>{heading.value}</a></li>)}</ul>
    </nav>}
    <article className="markdown-body guide-doc-markdown">{blocks.map((block, index) => {
    const key = `block-${index}`;
    if (block.type === 'h1') return <h1 id={block.id} key={key}>{inline(block.value, key)}</h1>;
    if (block.type === 'h2') return <h2 id={block.id} key={key}>{inline(block.value, key)}</h2>;
    if (block.type === 'h3') return <h3 id={block.id} key={key}>{inline(block.value, key)}</h3>;
    if (block.type === 'p') return <p key={key}>{inline(block.value, key)}</p>;
    if (block.type === 'quote') return <blockquote key={key}>{inline(block.value, key)}</blockquote>;
    if (block.type === 'rule') return <hr key={key} />;
    if (block.type === 'code') return <pre key={key}><code>{block.value}</code></pre>;
    if (block.type === 'ul' || block.type === 'ol') {
      const List = block.type;
      return <List key={key}>{block.items.map((item, itemIndex) => <li key={`${key}-${itemIndex}`}>{inline(item, `${key}-${itemIndex}`)}</li>)}</List>;
    }
    return <div className="markdown-table-wrap" key={key}><table><thead><tr>{block.headers.map((header, cellIndex) => <th key={cellIndex}>{inline(header, `${key}-head-${cellIndex}`)}</th>)}</tr></thead><tbody>{block.rows.map((row, rowIndex) => <tr key={`${key}-row-${rowIndex}`}>{block.headers.map((_, cellIndex) => <td key={cellIndex}>{inline(row[cellIndex] || '', `${key}-${rowIndex}-${cellIndex}`)}</td>)}</tr>)}</tbody></table></div>;
  })}</article>
  </div>;
}

export default function DocumentationPage() {
  const { docId } = useParams();
  const document = documents[docId];
  const [source, setSource] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let active = true;
    if (!document) { setError('找不到這份教學文件。'); setLoading(false); return undefined; }
    setLoading(true); setError('');
    fetch(`/docs/${document.file}`, { headers: { Accept: 'text/plain' } })
      .then((response) => { if (!response.ok) throw new Error(`文件載入失敗（HTTP ${response.status}）`); return response.text(); })
      .then((text) => { if (active) setSource(text); })
      .catch((reason) => { if (active) setError(reason.message); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [document]);

  if (!document) return <main className="page"><Notice error={error} /><Link to="/guide">回使用教學</Link></main>;
  return <main className="page document-page">
    <PageHeader eyebrow="使用教學" title={document.title} description={document.description} actions={<Link className="button" to="/guide">所有教學</Link>} />
    <Notice error={error} />
    {loading ? <Loading text="載入教學文件…" /> : <Markdown source={source} />}
  </main>;
}
