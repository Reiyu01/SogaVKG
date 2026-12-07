// The SogaVKG mark: a few connected nodes, the same drawing as the favicon.
export function BrandMark({ size = 32, className = '' }) {
  return <svg className={`brand-mark ${className}`} width={size} height={size} viewBox="0 0 64 64" aria-hidden="true" focusable="false">
    <rect width="64" height="64" rx="14" fill="var(--brand-mark-bg, #087e8b)" />
    <g stroke="#fff" strokeWidth="3.2" strokeLinecap="round" opacity=".75"><path d="M20 22 44 18M20 22l10 22M44 18 30 44M44 18l4 22" /></g>
    <g fill="#fff"><circle cx="20" cy="22" r="6" /><circle cx="44" cy="18" r="5" /><circle cx="30" cy="44" r="7" /><circle cx="48" cy="40" r="4" /></g>
  </svg>;
}
