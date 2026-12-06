import { ref, shallowRef } from "vue";
import { ApiError, errorMessage, isRequestCancelled } from "../api/client";

type Tone = "success" | "info" | "warning";
interface Toast {
  id: number;
  message: string;
  tone: Tone;
}
interface ErrorOptions {
  title: string;
  retry?: () => unknown;
  blocking?: boolean;
}
interface ErrorDialog extends ErrorOptions {
  id: number;
  message: string;
}
const toasts = ref<Toast[]>([]);
const dialog = shallowRef<ErrorDialog>();
const retrying = ref(false);
let sequence = 0;
const timers = new Map<number, ReturnType<typeof setTimeout>>();

function dismissToast(id: number) {
  toasts.value = toasts.value.filter((toast) => toast.id !== id);
  clearTimeout(timers.get(id));
  timers.delete(id);
}
function notify(message: string, tone: Tone = "success") {
  for (const toast of toasts.value)
    if (toast.message === message) dismissToast(toast.id);
  while (toasts.value.length >= 3) dismissToast(toasts.value[0]!.id);
  const id = ++sequence;
  toasts.value.push({ id, message, tone });
  timers.set(
    id,
    setTimeout(() => dismissToast(id), 4500),
  );
}
function reportError(error: unknown, options: ErrorOptions): string {
  const message = errorMessage(error);
  if (isRequestCancelled(error)) return message;
  const blocking =
    options.blocking ??
    (error instanceof ApiError &&
      ["network", "timeout", "server", "invalid-response"].includes(
        error.kind,
      ));
  if (blocking) {
    dialog.value = { ...options, id: ++sequence, message };
    retrying.value = false;
  }
  return message;
}
function dismissDialog() {
  dialog.value = undefined;
  retrying.value = false;
}
async function retryDialog() {
  const current = dialog.value;
  if (!current?.retry || retrying.value) return;
  retrying.value = true;
  try {
    const result = await current.retry();
    // An action may replace the dialog when its retry fails. Do not close the new error.
    if (dialog.value?.id === current.id && result !== false) dismissDialog();
  } catch (error) {
    reportError(error, { ...current, blocking: true });
  } finally {
    if (dialog.value?.id === current.id) retrying.value = false;
  }
}
export function useFeedback() {
  return {
    toasts,
    dialog,
    retrying,
    notify,
    reportError,
    dismissToast,
    dismissDialog,
    retryDialog,
  };
}
