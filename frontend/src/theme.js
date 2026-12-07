// Theme preference: 'system' follows the OS setting, otherwise 'light' or 'dark'.
const KEY = 'sogavkg:theme';
const listeners = new Set();

export function getThemePreference() {
  try { return localStorage.getItem(KEY) || 'system'; } catch { return 'system'; }
}

export function resolvedTheme(preference = getThemePreference()) {
  if (preference === 'light' || preference === 'dark') return preference;
  return typeof window !== 'undefined' && window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

export function applyTheme(preference = getThemePreference()) {
  const theme = resolvedTheme(preference);
  document.documentElement.dataset.theme = theme;
  document.querySelector('meta[name="theme-color"]')?.setAttribute('content', theme === 'dark' ? '#0f1a21' : '#f3f6f7');
  listeners.forEach((listener) => listener(theme));
}

export function setThemePreference(preference) {
  try { localStorage.setItem(KEY, preference); } catch { /* storage unavailable */ }
  applyTheme(preference);
}

export function onThemeChange(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function watchSystemTheme() {
  const query = window.matchMedia?.('(prefers-color-scheme: dark)');
  query?.addEventListener?.('change', () => { if (getThemePreference() === 'system') applyTheme('system'); });
}
