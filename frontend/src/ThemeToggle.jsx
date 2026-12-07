import { useState } from 'react';
import { getThemePreference, setThemePreference } from './theme';

const options = [['system', '跟隨系統'], ['light', '淺色'], ['dark', '深色']];

// Cycles light → dark → follow system; the label always says what is active now.
export default function ThemeToggle({ compact = false }) {
  const [preference, setPreference] = useState(getThemePreference);
  const index = Math.max(0, options.findIndex(([value]) => value === preference));
  const label = options[index][1];
  function next() {
    const value = options[(index + 1) % options.length][0];
    setThemePreference(value);
    setPreference(value);
  }
  return <button type="button" className="sidebar-theme" onClick={next} title={`外觀：${label}（點擊切換）`} aria-label={`外觀：${label}，點擊切換`}>
    <svg className="nav-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {preference === 'dark' ? <path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5Z" />
        : preference === 'light' ? <><circle cx="12" cy="12" r="4" /><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" /></>
        : <><rect x="3" y="4" width="18" height="13" rx="2" /><path d="M8 21h8M12 17v4" /></>}
    </svg>
    {!compact && <span>外觀：{label}</span>}
  </button>;
}
