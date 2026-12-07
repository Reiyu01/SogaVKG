import { useEffect, useRef, useState } from 'react';
import { closeDialog, dismissToast, subscribeFeedback } from './feedback';

function ConfirmDialog({ dialog }) {
  const panel = useRef(null);
  const confirmButton = useRef(null);
  const cancelButton = useRef(null);
  useEffect(() => {
    const previous = document.activeElement;
    (dialog.danger ? cancelButton : confirmButton).current?.focus();
    const handle = (event) => {
      if (event.key === 'Escape') { event.preventDefault(); closeDialog(false); }
      if (event.key === 'Tab') {
        const items = [...panel.current.querySelectorAll('button')];
        const first = items[0], last = items[items.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
      }
    };
    document.addEventListener('keydown', handle);
    return () => { document.removeEventListener('keydown', handle); previous?.focus?.(); };
  }, [dialog]);
  return <div className="confirm-backdrop" onMouseDown={(event) => { if (event.target === event.currentTarget) closeDialog(false); }}>
    <div className="confirm-dialog" role="alertdialog" aria-modal="true" aria-labelledby={`dialog-title-${dialog.id}`} aria-describedby={dialog.message ? `dialog-message-${dialog.id}` : undefined} ref={panel}>
      <div className={`confirm-icon ${dialog.danger ? 'danger' : ''}`} aria-hidden="true">{dialog.danger ? '!' : '?'}</div>
      <div className="confirm-body">
        <h2 id={`dialog-title-${dialog.id}`}>{dialog.title}</h2>
        {dialog.message && <p id={`dialog-message-${dialog.id}`}>{dialog.message}</p>}
      </div>
      <div className="confirm-actions">
        <button type="button" ref={cancelButton} onClick={() => closeDialog(false)}>{dialog.cancelLabel}</button>
        <button type="button" ref={confirmButton} className={dialog.danger ? 'danger-solid' : 'primary'} onClick={() => closeDialog(true)}>{dialog.confirmLabel}</button>
      </div>
    </div>
  </div>;
}

export default function FeedbackHost() {
  const [state, setState] = useState({ dialog: null, toasts: [] });
  useEffect(() => subscribeFeedback(setState), []);
  return <>
    {state.dialog && <ConfirmDialog key={state.dialog.id} dialog={state.dialog} />}
    <div className="toast-region" aria-live="polite" aria-atomic="false">
      {state.toasts.map((item) => <div key={item.id} className={`toast ${item.tone}`} role={item.tone === 'error' ? 'alert' : 'status'}>
        <span className="toast-mark" aria-hidden="true">{item.tone === 'error' ? '!' : item.tone === 'info' ? 'i' : '✓'}</span>
        <span className="toast-message">{item.message}</span>
        <button type="button" className="toast-close" aria-label="關閉提示" onClick={() => dismissToast(item.id)}>×</button>
      </div>)}
    </div>
  </>;
}
