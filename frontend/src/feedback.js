// App-wide feedback: styled confirmation dialogs and toast messages.
// Pages call confirmDialog()/toast() directly; <FeedbackHost /> renders them.
let listeners = new Set();
let state = { dialog: null, toasts: [] };
let nextId = 1;

function emit(next) {
  state = { ...state, ...next };
  for (const listener of listeners) listener(state);
}

export function subscribeFeedback(listener) {
  listeners.add(listener);
  listener(state);
  return () => listeners.delete(listener);
}

/**
 * Ask the user to confirm an action. Resolves true when confirmed.
 * @param {{ title: string, message?: string, confirmLabel?: string, cancelLabel?: string, danger?: boolean }} options
 */
export function confirmDialog(options) {
  if (typeof options === 'string') options = { title: options };
  return new Promise((resolve) => {
    state.dialog?.resolve(false);
    emit({ dialog: { id: nextId++, confirmLabel: '確定', cancelLabel: '取消', danger: false, ...options, resolve } });
  });
}

export function closeDialog(result) {
  const dialog = state.dialog;
  if (!dialog) return;
  emit({ dialog: null });
  dialog.resolve(result);
}

/** Show a short message in the corner. tone: 'success' | 'error' | 'info' */
export function toast(message, tone = 'success', { duration } = {}) {
  if (!message) return;
  const id = nextId++;
  emit({ toasts: [...state.toasts.slice(-3), { id, message, tone }] });
  const ms = duration ?? (tone === 'error' ? 8000 : 4500);
  if (ms > 0) setTimeout(() => dismissToast(id), ms);
  return id;
}

export function dismissToast(id) {
  if (!state.toasts.some((item) => item.id === id)) return;
  emit({ toasts: state.toasts.filter((item) => item.id !== id) });
}

export function resetFeedbackForTests() {
  listeners = new Set();
  state = { dialog: null, toasts: [] };
}
