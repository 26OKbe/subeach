import { computed, onMounted, onUnmounted, ref } from "vue";
import type { NewTodo, Todo } from "../types/todo";
import { useFeedback } from "./useFeedback";

const STORAGE_KEY = "faq.todos.v1";
function localDate() {
  const date = new Date();
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
}
function validDate(value: string) {
  if (value === "") return true;
  if (!/^\d{4}-\d{2}-\d{2}$/.test(value)) return false;
  const date = new Date(`${value}T12:00:00`);
  return (
    Number.isFinite(date.getTime()) &&
    date.getFullYear() === Number(value.slice(0, 4)) &&
    date.getMonth() + 1 === Number(value.slice(5, 7)) &&
    date.getDate() === Number(value.slice(8))
  );
}
function isTodo(value: unknown): value is Todo {
  if (!value || typeof value !== "object") return false;
  const item = value as Partial<Todo>;
  return (
    typeof item.id === "string" &&
    typeof item.title === "string" &&
    item.title.length > 0 &&
    item.title.length <= 100 &&
    ["normal", "important", "urgent"].includes(item.priority ?? "") &&
    typeof item.dueDate === "string" &&
    validDate(item.dueDate) &&
    typeof item.done === "boolean" &&
    typeof item.seen === "boolean" &&
    typeof item.createdAt === "string" &&
    (item.sourceMessageId === undefined ||
      typeof item.sourceMessageId === "string")
  );
}

class TodoValidationError extends Error {}
interface TodoOperation {
  apply: (current: Todo[]) => Todo[];
  successMessage: string;
  onSaved?: () => void;
  silent?: boolean;
}

export function useTodos(preview: boolean) {
  const items = ref<Todo[]>([]);
  const today = ref(localDate());
  const error = ref("");
  const feedback = ref("");
  const canRetry = ref(false);
  const { notify, reportError } = useFeedback();
  let failedOperation: TodoOperation | undefined;
  function readStored(): Todo[] {
    if (preview) return items.value;
    const raw: unknown = JSON.parse(localStorage.getItem(STORAGE_KEY) ?? "[]");
    if (!Array.isArray(raw) || raw.length > 200 || !raw.every(isTodo))
      throw new Error("invalid data");
    if (new Set(raw.map((item) => item.id)).size !== raw.length)
      throw new Error("duplicate ids");
    return raw;
  }
  function load(announce = false): boolean {
    try {
      items.value = readStored();
      error.value = "";
      canRetry.value = failedOperation !== undefined;
      if (announce) notify("已重新读取本机待办。", "info");
      return true;
    } catch {
      error.value =
        "无法读取本机待办，已有内容未被覆盖。请检查浏览器存储权限后重试。";
      canRetry.value = true;
      return false;
    }
  }
  load();
  const pending = computed(() => items.value.filter((item) => !item.done));
  const overdue = (item: Todo) =>
    !item.done && item.dueDate !== "" && item.dueDate < today.value;
  const overdueCount = computed(() => items.value.filter(overdue).length);
  const unreadCount = computed(
    () => pending.value.filter((item) => !item.seen).length,
  );
  const attentionCount = computed(
    () => pending.value.filter((item) => !item.seen || overdue(item)).length,
  );
  function validationFailed(message: string): false {
    error.value = message;
    feedback.value = message;
    notify(message, "warning");
    return false;
  }
  function commit(operation: TodoOperation): boolean {
    let current: Todo[];
    try {
      // Read fresh before each mutation; localStorage cannot provide full CAS.
      current = readStored();
    } catch {
      failedOperation = operation;
      canRetry.value = true;
      error.value = "无法读取本机待办，本次修改未保存，已有内容未被覆盖。";
      if (!operation.silent)
        reportError(new Error(error.value), {
          title: "待办无法保存",
          blocking: true,
          retry: () => {
            retry();
          },
        });
      return false;
    }
    let next: Todo[];
    try {
      next = operation.apply(current);
    } catch (cause) {
      if (!(cause instanceof TodoValidationError)) throw cause;
      items.value = current;
      failedOperation = undefined;
      canRetry.value = false;
      return validationFailed(cause.message);
    }
    try {
      if (!preview) localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
    } catch {
      failedOperation = operation;
      canRetry.value = true;
      error.value =
        "待办未能保存，内容已保留。请检查浏览器存储空间或权限后重试。";
      if (!operation.silent)
        reportError(new Error(error.value), {
          title: "待办无法保存",
          blocking: true,
          retry: () => {
            retry();
          },
        });
      return false;
    }
    items.value = next;
    error.value = "";
    failedOperation = undefined;
    canRetry.value = false;
    if (!operation.silent) {
      feedback.value = operation.successMessage;
      notify(operation.successMessage);
    }
    operation.onSaved?.();
    return true;
  }
  function add(input: NewTodo, seen = false, onSaved?: () => void): boolean {
    const title = input.title.trim();
    if (!title || title.length > 100)
      return validationFailed("请填写 1～100 字的待办内容。");
    if (!validDate(input.dueDate))
      return validationFailed("请选择有效的截止日期。");
    if (!["normal", "important", "urgent"].includes(input.priority))
      return validationFailed("请选择有效的优先级。");
    const added: Todo = {
      ...input,
      title,
      id: crypto.randomUUID(),
      done: false,
      seen,
      createdAt: new Date().toISOString(),
    };
    return commit({
      apply(current) {
        // Keep the operation id on retry so an already-saved entry is not duplicated.
        if (current.some((item) => item.id === added.id)) return current;
        if (
          added.sourceMessageId &&
          current.some(
            (item) =>
              !item.done && item.sourceMessageId === added.sourceMessageId,
          )
        )
          throw new TodoValidationError("这条回答已经在待办中。");
        if (current.length >= 200)
          throw new TodoValidationError(
            "已达到 200 条上限，请先删除不再需要的待办。",
          );
        return [added, ...current];
      },
      successMessage: preview ? "已加入预览待办。" : "已加入本机待办。",
      onSaved,
    });
  }
  function toggle(id: string): boolean {
    const item = items.value.find((candidate) => candidate.id === id);
    if (!item) return validationFailed("这条待办已不存在，请重新读取列表。");
    const done = !item.done;
    return commit({
      apply(current) {
        if (!current.some((candidate) => candidate.id === id))
          throw new TodoValidationError(
            "这条待办已在其他页面删除，请查看最新列表。",
          );
        return current.map((candidate) =>
          candidate.id === id ? { ...candidate, done, seen: true } : candidate,
        );
      },
      successMessage: done ? "已完成这项待办。" : "已恢复为待完成。",
    });
  }
  function remove(id: string): boolean {
    return commit({
      apply: (current) => current.filter((item) => item.id !== id),
      successMessage: "已删除待办。",
    });
  }
  function markSeen() {
    if (unreadCount.value && !failedOperation)
      commit({
        apply: (current) => current.map((item) => ({ ...item, seen: true })),
        successMessage: "",
        silent: true,
      });
  }
  function retry(): boolean {
    if (failedOperation) return commit(failedOperation);
    const loaded = load(true);
    if (!loaded)
      reportError(new Error(error.value), {
        title: "仍无法读取待办",
        blocking: true,
        retry: () => {
          retry();
        },
      });
    return loaded;
  }
  function storageChanged(event: StorageEvent) {
    if (event.key === STORAGE_KEY || event.key === null) {
      const before = JSON.stringify(items.value);
      if (load() && before !== JSON.stringify(items.value))
        notify("待办已同步其他页面的修改。", "info");
    }
  }
  let clock: ReturnType<typeof setInterval> | undefined;
  onMounted(() => {
    window.addEventListener("storage", storageChanged);
    clock = setInterval(() => {
      today.value = localDate();
    }, 60000);
  });
  onUnmounted(() => {
    window.removeEventListener("storage", storageChanged);
    if (clock) clearInterval(clock);
  });
  return {
    items,
    pending,
    overdue,
    overdueCount,
    unreadCount,
    attentionCount,
    error,
    feedback,
    canRetry,
    add,
    toggle,
    remove,
    markSeen,
    retry,
    reload: () => load(true),
  };
}
