import { useCallback, useEffect, useState } from 'react';
import { apiUrl } from './config';

export function authenticatedFetch(input, options = {}) {
  return fetch(input, { ...options, credentials: 'include' }).catch((error) => {
    if (error?.name === 'AbortError') throw error;
    throw new Error('無法連線到伺服器。請確認網路連線，或稍後再試一次。', { cause: error });
  });
}

// Plain-language hints for common HTTP failures, shown before any technical detail.
const statusHints = {
  401: '登入狀態已過期，請重新登入。',
  403: '你沒有執行這個操作的權限，請聯絡專案擁有者或管理者。',
  404: '找不到要操作的資料，可能已被移除或改名。',
  408: '伺服器等待逾時，請稍後再試一次。',
  413: '上傳的檔案或資料太大，請縮小後再試。',
  429: '操作太頻繁，請稍候片刻再試。',
};
const hasCjk = (text) => /[\u3400-\u9fff]/.test(text);
function friendly(status, detail) {
  const hint = statusHints[status] || (status >= 500 ? '伺服器暫時無法處理這個請求，請稍後再試；若持續發生，請聯絡系統管理者。' : '');
  if (!detail) return hint || `請求失敗（HTTP ${status}），請稍後重試。`;
  if (hasCjk(detail) || !hint && status < 500) return detail;
  return `${hint}（技術訊息：${detail}）`;
}

export function formatApiError(body, status, contentType = '') {
  const detail = body?.detail;
  if (typeof detail === 'string') return friendly(status, detail);
  if (Array.isArray(detail)) return friendly(status === 422 ? 400 : status, detail.map((item) => item.msg).filter(Boolean).join('；')) || `請求失敗（HTTP ${status}）。`;
  if (detail && typeof detail === 'object') {
    const sourceStatus = detail.http_status && Number(detail.http_status) !== status ? `來源狀態 HTTP ${detail.http_status}` : `HTTP ${status}`;
    const parts = [detail.message || `請求失敗（${sourceStatus}）`, detail.action ? `處理方式：${detail.action}` : '', detail.code ? `錯誤代碼：${detail.code}` : '', detail.error_id ? `參考編號：${detail.error_id}` : ''].filter(Boolean);
    if (parts.length) return parts.join(' ');
  }
  if (body === null) return `API 回應不是有效 JSON（HTTP ${status}，Content-Type: ${contentType || '未提供'}）。請確認 API 路由與代理設定。`;
  return friendly(status, '');
}

export async function request(path, options = {}) {
  const response = await authenticatedFetch(apiUrl(path), {
    ...options,
    credentials: 'include',
    headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
  });
  const responseText = await response.text();
  let body = null;
  try { body = responseText ? JSON.parse(responseText) : null; } catch { body = null; }
  if (!response.ok) {
    throw new Error(formatApiError(body, response.status, response.headers.get('content-type') || ''));
  }
  if (body === null) throw new Error(`伺服器回應不是有效 JSON（HTTP ${response.status}，Content-Type: ${response.headers.get('content-type') || '未提供'}）。請確認 API 路由與代理設定。`);
  return body;
}

export function useResource(path, { keepData = false, timeoutMs = 0 } = {}) {
  const [state, setState] = useState({ data: null, error: '', path: null, revision: -1 });
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    if (!path) {
      setState({ data: null, error: '', path, revision });
      return undefined;
    }
    const controller = new AbortController();
    const timer = timeoutMs ? window.setTimeout(() => {
      controller.abort();
      setState({ data: null, error: '伺服器回應逾時，請重試。', path, revision });
    }, timeoutMs) : null;
    request(path, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setState({ data, error: '', path, revision }); })
      .catch((error) => { if (!controller.signal.aborted) setState({ data: null, error: error.message, path, revision }); })
      .finally(() => window.clearTimeout(timer));
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [path, revision, timeoutMs]);
  const loading = Boolean(path) && (state.path !== path || state.revision !== revision);
  const data = state.path === path && (!loading || keepData) ? state.data : null;
  return { data, loading, error: !loading && state.path === path ? state.error : '', reload };
}

export function useProjectList(path, { limit = 30, timeoutMs = 45000 } = {}) {
  const [offset, setOffset] = useState(0);
  const [keyword, setKeyword] = useState('');
  const params = new URLSearchParams({ limit, offset });
  if (keyword) params.set('keyword', keyword);
  const resource = useResource(path ? `${path}&${params}` : null, { keepData: true, timeoutMs });
  const total = resource.data?.total;
  useEffect(() => {
    if (total !== undefined && offset > 0 && offset >= total) {
      setOffset(Math.max(0, Math.floor((total - 1) / limit) * limit));
    }
  }, [total, offset, limit]);
  return {
    ...resource, offset, limit, total, keyword,
    search: (value) => { setKeyword(value.trim()); setOffset(0); },
    previous: () => setOffset((value) => Math.max(0, value - limit)),
    next: () => setOffset((value) => value + limit),
  };
}

export function invalidateProjectView(projectId, { clearDraft = false } = {}) {
  try {
    sessionStorage.removeItem(`sogavkg:graph-view:${projectId}`);
    if (clearDraft) sessionStorage.removeItem(`sogavkg:builder-draft:${projectId}`);
  } catch { /* Storage is optional. */ }
  window.dispatchEvent(new Event('project-updated'));
}

export function useUnsavedChanges(dirty) {
  useEffect(() => {
    if (!dirty) return;
    const unload = (event) => { event.preventDefault(); event.returnValue = ''; };
    const confirm = () => window.confirm('有尚未儲存的變更。確定離開目前編輯畫面？');
    const project = (event) => { if (!confirm()) event.preventDefault(); };
    const navigate = (event) => {
      const link = event.target.closest?.('a[href]');
      if (!link || event.ctrlKey || event.metaKey || link.target === '_blank' || link.href === window.location.href) return;
      if (!confirm()) { event.preventDefault(); event.stopPropagation(); }
    };
    window.addEventListener('beforeunload', unload);
    window.addEventListener('before-project-switch', project);
    document.addEventListener('click', navigate, true);
    return () => {
      window.removeEventListener('beforeunload', unload);
      window.removeEventListener('before-project-switch', project);
      document.removeEventListener('click', navigate, true);
    };
  }, [dirty]);
}
