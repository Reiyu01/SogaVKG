import { useState } from 'react';

export function ProjectListSearch({ list, label }) {
  const [text, setText] = useState(list.keyword);
  return <form className="actions" role="search" onSubmit={(event) => { event.preventDefault(); list.search(text); }}>
    <label>{label}<input type="search" value={text} maxLength={200} onChange={(event) => setText(event.target.value)} /></label>
    <button type="submit">搜尋</button>
    {list.keyword && <button type="button" onClick={() => { setText(''); list.search(''); }}>清除搜尋</button>}
  </form>;
}

export function ProjectListPagination({ list }) {
  if (list.total === undefined || list.total <= list.limit) return null;
  return <nav className="row-between" aria-label="清單分頁">
    <span aria-live="polite">第 {list.offset + 1}–{Math.min(list.offset + list.limit, list.total)} 筆，共 {list.total} 筆</span>
    <div className="actions">
      <button disabled={list.loading || !list.offset} onClick={list.previous}>上一頁</button>
      <button disabled={list.loading || list.offset + list.limit >= list.total} onClick={list.next}>下一頁</button>
    </div>
  </nav>;
}
