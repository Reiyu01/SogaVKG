import { useLayoutEffect, useMemo, useRef, useState } from 'react';

const itemWidth = 220;
const controlsWidth = 100;

function sourceLabel(name) {
  const separator = name.indexOf(' · ');
  const path = separator < 0 ? name : name.slice(0, separator);
  const sheet = separator < 0 ? '' : name.slice(separator);
  const slash = path.lastIndexOf('/');
  return { label: slash > 0 ? `…/${path.slice(slash + 1)}` : path, sheet };
}

export default function GraphSourceLegend({ metadata }) {
  const sources = useMemo(() => [
    ...new Map(Object.values(metadata).map((item) => [item.name || '未命名', item.color])),
  ], [metadata]);
  const container = useRef(null);
  const [width, setWidth] = useState(0);
  const [start, setStart] = useState(0);
  const [direction, setDirection] = useState('');
  const hasSources = sources.length > 0;

  useLayoutEffect(() => {
    const element = container.current;
    if (!element) return undefined;
    setWidth(element.clientWidth);
    const observer = new ResizeObserver(([entry]) => setWidth(entry.contentRect.width));
    observer.observe(element);
    return () => observer.disconnect();
  }, [hasSources]);

  const hasControls = sources.length > Math.max(1, Math.floor(width / itemWidth));
  const pageSize = Math.max(1, Math.floor((width - (hasControls ? controlsWidth : 0)) / itemWidth));
  const page = Math.min(Math.floor(start / pageSize), Math.max(0, Math.ceil(sources.length / pageSize) - 1));
  const first = page * pageSize;
  const visibleSources = sources.slice(first, first + pageSize);
  function move(step) {
    const next = first + step * pageSize;
    if (next < 0 || next >= sources.length) return;
    setDirection(step > 0 ? 'forward' : 'backward');
    setStart(next);
  }

  if (!hasSources) return null;
  return <div className="graph-source-legend" ref={container} role="group" aria-label="資料類型圖例">
    {hasControls && <button type="button" className="graph-source-legend-arrow" aria-label="上一組資料類型"
      aria-disabled={first === 0} onClick={() => move(-1)}><span aria-hidden="true">‹</span></button>}
    <div className="graph-source-legend-viewport">
      <div key={first} className="graph-source-legend-items" data-direction={direction}>
        {visibleSources.map(([name, color]) => {
          const { label, sheet } = sourceLabel(name);
          return <small key={name} className="graph-source-legend-item" title={name}>
            <span className="graph-source-legend-dot" style={{ backgroundColor: color }} aria-hidden="true" />
            <span className="graph-source-legend-label" aria-hidden="true">{label}</span>
            {sheet && <span className="graph-source-legend-sheet" aria-hidden="true">{sheet}</span>}
            <span className="graph-source-legend-sr">{name}</span>
          </small>;
        })}
      </div>
    </div>
    {hasControls && <button type="button" className="graph-source-legend-arrow" aria-label="下一組資料類型"
      aria-disabled={first + pageSize >= sources.length} onClick={() => move(1)}><span aria-hidden="true">›</span></button>}
    {hasControls && <span className="graph-source-legend-sr" aria-live="polite">
      第 {first + 1} 至 {first + visibleSources.length} 個資料類型，共 {sources.length} 個
    </span>}
  </div>;
}
