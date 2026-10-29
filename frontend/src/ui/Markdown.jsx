import { useMemo } from 'react';

function inline(text, keyPrefix) {
  const pattern = /(\*\*[^*]+\*\*|(?<!\*)\*[^*\n]+\*(?!\*)|`[^`]+`|\[[^\]]+\]\([^)]+\))/g;
  return String(text).split(pattern).map((piece, index) => {
    const key = `${keyPrefix}-${index}`;
    if (piece.startsWith('**') && piece.endsWith('**')) return <strong key={key}>{piece.slice(2, -2)}</strong>;
    if (piece.startsWith('*') && piece.endsWith('*')) return <em key={key}>{piece.slice(1, -1)}</em>;
    if (piece.startsWith('`') && piece.endsWith('`')) return <code key={key}>{piece.slice(1, -1)}</code>;
    const link = piece.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
    if (link) {
      const [, label, rawHref] = link;
      const href = rawHref.trim();
      if (/^(https?:\/\/|mailto:|\/|#)/i.test(href) && !/^\/\//.test(href)) {
        const external = /^https?:\/\//i.test(href);
        return <a key={key} href={href} target={external ? '_blank' : undefined} rel={external ? 'noopener noreferrer' : undefined}>{label}</a>;
      }
      return piece;
    }
    return piece;
  });
}

function cells(line) {
  return line.trim().replace(/^\|/, '').replace(/\|$/, '').split('|').map((cell) => cell.trim());
}

export default function Markdown({ source, className = 'markdown-body' }) {
  const blocks = useMemo(() => {
    const lines = String(source || '').replace(/^\uFEFF/, '').replace(/\r\n/g, '\n').split('\n');
    const result = [];
    let index = 0;
    while (index < lines.length) {
      const line = lines[index].trim();
      if (!line) { index += 1; continue; }
      if (line.startsWith('```')) {
        const code = [];
        index += 1;
        while (index < lines.length && !lines[index].trim().startsWith('```')) code.push(lines[index++]);
        if (index < lines.length) index += 1;
        result.push({ type: 'code', value: code.join('\n') });
        continue;
      }
      const heading = line.match(/^(#{1,6})\s+(.+)$/);
      if (heading) { result.push({ type: `h${Math.min(heading[1].length, 3)}`, value: heading[2] }); index += 1; continue; }
      if (/^---+$/.test(line)) { result.push({ type: 'rule' }); index += 1; continue; }
      if (line.startsWith('>')) {
        const quote = [];
        while (index < lines.length && lines[index].trim().startsWith('>')) quote.push(lines[index++].trim().replace(/^>\s?/, ''));
        result.push({ type: 'quote', value: quote.join(' ') });
        continue;
      }
      if (line.includes('|') && index + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[index + 1])) {
        const headers = cells(line);
        index += 2;
        const rows = [];
        while (index < lines.length && lines[index].includes('|') && lines[index].trim()) rows.push(cells(lines[index++]));
        result.push({ type: 'table', headers, rows });
        continue;
      }
      // Be tolerant of model output that emits pipe-delimited rows without the
      // Markdown separator line. The first row becomes the header.
      if (line.startsWith('|') && line.endsWith('|') && index + 1 < lines.length && lines[index + 1].trim().startsWith('|')) {
        const headers = cells(line);
        index += 1;
        const rows = [];
        while (index < lines.length && lines[index].trim().startsWith('|')) rows.push(cells(lines[index++]));
        result.push({ type: 'table', headers, rows });
        continue;
      }
      if (line.startsWith('|') && line.endsWith('|')) {
        const values = cells(line);
        result.push({ type: 'table', headers: values.map((_, cellIndex) => `欄位 ${cellIndex + 1}`), rows: [values] });
        index += 1;
        continue;
      }
      const numbered = /^\d+[.)]\s+/.test(line);
      const bullet = /^[-*+]\s+/.test(line);
      if (numbered || bullet) {
        const ordered = numbered;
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
      while (index < lines.length && lines[index].trim() && !/^(#{1,6})\s|^```|^>\s?|^---+$|^\d+[.)]\s+|^[-*+]\s+/.test(lines[index].trim())) {
        if (lines[index].includes('|') && index + 1 < lines.length && /^\s*\|?\s*:?-{3,}/.test(lines[index + 1])) break;
        paragraph.push(lines[index].trim());
        index += 1;
      }
      result.push({ type: 'p', value: paragraph.join(' ') });
    }
    return result;
  }, [source]);

  return <div className={className}>{blocks.map((block, index) => {
    const key = `block-${index}`;
    if (/^h[1-3]$/.test(block.type)) { const Heading = block.type; return <Heading key={key}>{inline(block.value, key)}</Heading>; }
    if (block.type === 'p') return <p key={key}>{inline(block.value, key)}</p>;
    if (block.type === 'quote') return <blockquote key={key}>{inline(block.value, key)}</blockquote>;
    if (block.type === 'rule') return <hr key={key} />;
    if (block.type === 'code') return <pre key={key}><code>{block.value}</code></pre>;
    if (block.type === 'ul' || block.type === 'ol') {
      const List = block.type;
      return <List key={key}>{block.items.map((item, itemIndex) => <li key={`${key}-${itemIndex}`}>{inline(item, `${key}-${itemIndex}`)}</li>)}</List>;
    }
    return <div className="markdown-table-wrap" key={key}><table><thead><tr>{block.headers.map((header, cellIndex) => <th key={cellIndex}>{inline(header, `${key}-head-${cellIndex}`)}</th>)}</tr></thead><tbody>{block.rows.map((row, rowIndex) => <tr key={`${key}-row-${rowIndex}`}>{block.headers.map((_, cellIndex) => <td key={cellIndex}>{inline(row[cellIndex] || '', `${key}-${rowIndex}-${cellIndex}`)}</td>)}</tr>)}</tbody></table></div>;
  })}</div>;
}
