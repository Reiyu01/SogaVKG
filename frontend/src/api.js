import { useCallback, useEffect, useState } from 'react';
import { apiUrl } from './config';

export function authenticatedFetch(input, options = {}) {
  return fetch(input, { ...options, credentials: 'include' });
}

export async function request(path, options = {}) {
  const response = await authenticatedFetch(apiUrl(path), {
    ...options,
    credentials: 'include',
    headers: { ...(options.body ? { 'Content-Type': 'application/json' } : {}), ...options.headers },
  });
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    const message = typeof detail === 'string' ? detail : detail?.message
      || (Array.isArray(detail) ? detail.map((item) => item.msg).join('；') : null);
    throw new Error(message || `請求失敗（HTTP ${response.status}），請稍後重試。`);
  }
  if (body === null) throw new Error('伺服器未回傳有效的資料，請確認 API 連線設定。');
  return body;
}

export function useResource(path) {
  const [state, setState] = useState({ data: null, error: '', path: null, revision: -1 });
  const [revision, setRevision] = useState(0);
  const reload = useCallback(() => setRevision((value) => value + 1), []);
  useEffect(() => {
    const controller = new AbortController();
    request(path, { signal: controller.signal })
      .then((data) => { if (!controller.signal.aborted) setState({ data, error: '', path, revision }); })
      .catch((error) => { if (!controller.signal.aborted) setState({ data: null, error: error.message, path, revision }); });
    return () => controller.abort();
  }, [path, revision]);
  return { ...(state.path === path && state.revision === revision ? { ...state, loading: false } : { data: null, loading: true, error: '' }), reload };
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
