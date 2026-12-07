import { useEffect, useState } from 'react';
import { SearchField } from '../ui';

export function ProjectListSearch({ list, label }) {
  const [text, setText] = useState(list.keyword);
  const search = list.search;
  // Server-side search: wait until typing pauses, then query.
  useEffect(() => {
    if (text.trim() === list.keyword) return undefined;
    const timer = setTimeout(() => search(text.trim()), 350);
    return () => clearTimeout(timer);
  }, [text, list.keyword, search]);
  return <SearchField className="list-search" label={label} value={text} onChange={setText} onSubmit={(value) => search(value.trim())} />;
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
