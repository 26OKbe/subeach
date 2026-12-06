<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import {
  CalendarDays,
  Check,
  CircleAlert,
  ListTodo,
  Plus,
  Trash2,
  RefreshCw,
} from "@lucide/vue";
import AsyncButton from "../feedback/AsyncButton.vue";
import type { NewTodo, Priority, Todo } from "../../types/todo";
const props = defineProps<{
  items: Todo[];
  overdueCount: number;
  preview: boolean;
  error: string;
  canRetry: boolean;
  createTodo: (input: NewTodo, onSaved: () => void) => boolean;
  toggleTodo: (id: string) => boolean;
  removeTodo: (id: string) => boolean;
  retry: () => boolean;
  reload: () => boolean;
}>();
const title = ref("");
const priority = ref<Priority>("normal");
const dueDate = ref("");
const filter = ref<"pending" | "done" | "all">("pending");
const formError = ref("");
const savedNotice = ref("");
const confirmDeleteId = ref<string>();
const titleInput = ref<HTMLInputElement>();
let mounted = true;
onUnmounted(() => {
  mounted = false;
});
watch(
  [title, priority, dueDate],
  () => {
    savedNotice.value = "";
    formError.value = "";
  },
  { flush: "sync" },
);
const labels = { normal: "普通", important: "重要", urgent: "紧急" };
const visible = computed(() =>
  props.items.filter(
    (item) =>
      filter.value === "all" ||
      (filter.value === "done" ? item.done : !item.done),
  ),
);
const pendingCount = computed(
  () => props.items.filter((item) => !item.done).length,
);
function submit() {
  if (!title.value.trim()) return;
  formError.value = "";
  savedNotice.value = "";
  const input: NewTodo = {
    title: title.value,
    priority: priority.value,
    dueDate: dueDate.value,
  };
  const accepted = props.createTodo(input, () => {
    if (!mounted) return;
    // A failed storage write may succeed through the global retry dialog later.
    // Only clear the original draft, never text edited while that retry was pending.
    if (
      title.value === input.title &&
      priority.value === input.priority &&
      dueDate.value === input.dueDate
    ) {
      title.value = "";
      dueDate.value = "";
      priority.value = "normal";
    }
    formError.value = "";
    savedNotice.value = props.preview
      ? "已添加到预览待办。"
      : "已保存到本机待办。";
    filter.value = "pending";
    titleInput.value?.focus();
  });
  if (!accepted)
    formError.value = "未添加成功，输入已保留。请根据上方提示重试。";
}
function changeDone(item: Todo, event: Event) {
  const checkbox = event.target as HTMLInputElement;
  if (!props.toggleTodo(item.id)) checkbox.checked = item.done;
}
async function requestDelete(id: string, event: MouseEvent) {
  confirmDeleteId.value = id;
  const row = (event.currentTarget as HTMLElement).closest("li");
  await nextTick();
  row?.querySelector<HTMLButtonElement>(".cancel-delete")?.focus();
}
async function cancelDelete(event: Event) {
  const row = (event.currentTarget as HTMLElement).closest("li");
  confirmDeleteId.value = undefined;
  await nextTick();
  row?.querySelector<HTMLButtonElement>(".task-delete")?.focus();
}
function remove(id: string) {
  if (props.removeTodo(id)) {
    confirmDeleteId.value = undefined;
    void nextTick(() => titleInput.value?.focus());
  }
}
watch(
  () => props.items,
  () => {
    if (
      confirmDeleteId.value &&
      !props.items.some((item) => item.id === confirmDeleteId.value)
    ) {
      confirmDeleteId.value = undefined;
      void nextTick(() => titleInput.value?.focus());
    }
  },
);
</script>
<template>
  <section class="task-page">
    <div class="task-heading">
      <div>
        <h1>我的待办</h1>
        <p>记下咨询后的下一步，完成一项，少惦记一件。</p>
      </div>
      <div class="task-heading-actions">
        <AsyncButton
          class="text-button"
          aria-label="重新读取待办"
          @click="reload"
          ><RefreshCw :size="15" />重新读取</AsyncButton
        ><span class="semantic-tag info"
          ><ListTodo :size="14" />{{ pendingCount }} 项未完成</span
        >
      </div>
    </div>
    <div v-if="overdueCount" class="inline-notice danger" role="status">
      <CircleAlert :size="17" /><span
        ><strong>{{ overdueCount }} 项待办已过期</strong
        >，可以处理后勾选完成。</span
      >
    </div>
    <div
      v-if="error"
      class="inline-notice danger task-storage-error"
      role="alert"
    >
      <span>{{ error }}</span
      ><AsyncButton v-if="canRetry" class="text-button" @click="retry"
        >重试</AsyncButton
      >
    </div>
    <form class="task-form" @submit.prevent="submit">
      <label class="task-title-field"
        >待办内容<input
          v-model="title"
          ref="titleInput"
          maxlength="100"
          placeholder="例如：查看退款到账进度"
          required
      /></label>
      <div class="task-form-bottom">
        <label
          >优先级<select v-model="priority" aria-label="优先级">
            <option value="normal">普通</option>
            <option value="important">重要</option>
            <option value="urgent">紧急</option>
          </select></label
        ><label>截止日期<input v-model="dueDate" type="date" /></label
        ><AsyncButton
          class="primary-button"
          type="submit"
          :disabled="!title.trim()"
        >
          <Plus :size="16" />添加待办
        </AsyncButton>
      </div>
      <p v-if="formError" class="task-form-error" role="alert">
        {{ formError }}
      </p>
      <p v-else-if="savedNotice" class="task-saved-notice" role="status">
        {{ savedNotice }}
      </p>
    </form>
    <div class="task-filters" aria-label="待办筛选">
      <button
        v-for="option in [
          ['pending', '待完成'],
          ['done', '已完成'],
          ['all', '全部'],
        ] as const"
        :key="option[0]"
        :aria-pressed="filter === option[0]"
        @click="filter = option[0]"
      >
        {{ option[1] }}
      </button>
    </div>
    <div v-if="!visible.length" class="task-empty">
      <CircleAlert v-if="canRetry && error" :size="28" /><Check
        v-else
        :size="28"
      /><strong>{{
        canRetry && error
          ? "待办暂时无法显示"
          : filter === "done"
            ? "还没有完成记录"
            : "这里没有待办事项"
      }}</strong>
      <p>
        {{
          canRetry && error
            ? "请先处理上方提示，已有存储不会被清空。"
            : "可以直接添加，也可以从客服回答中加入待办。"
        }}
      </p>
    </div>
    <ul v-else class="task-items">
      <li
        v-for="item in visible"
        :key="item.id"
        class="task-item"
        :class="{ done: item.done }"
      >
        <label class="task-check"
          ><input
            type="checkbox"
            :checked="item.done"
            :aria-label="`完成待办：${item.title}`"
            @change="changeDone(item, $event)"
          /><span class="sr-only">完成待办</span></label
        >
        <div class="task-copy">
          <strong>{{ item.title }}</strong>
          <div class="task-meta">
            <span
              class="semantic-tag"
              :class="
                item.done
                  ? 'success'
                  : item.priority === 'urgent'
                    ? 'danger'
                    : item.priority === 'important'
                      ? 'warning'
                      : 'info'
              "
              >{{ item.done ? "已完成" : labels[item.priority] }}</span
            ><span v-if="item.dueDate" class="task-date"
              ><CalendarDays :size="13" />{{ item.dueDate }}</span
            ><span v-if="item.sourceMessageId">来自客服回答</span>
          </div>
          <div
            v-if="confirmDeleteId === item.id"
            class="task-delete-confirm"
            role="group"
            :aria-label="`确认删除待办：${item.title}`"
            @keydown.esc.prevent="cancelDelete"
          >
            <span>删除这项待办？</span
            ><AsyncButton
              class="text-button cancel-delete"
              @click="cancelDelete"
              >取消</AsyncButton
            ><AsyncButton
              class="text-button confirm-delete"
              @click="remove(item.id)"
              >确认删除</AsyncButton
            >
          </div>
        </div>
        <button
          class="task-delete"
          :aria-label="`删除待办：${item.title}`"
          :aria-expanded="confirmDeleteId === item.id"
          @click="requestDelete(item.id, $event)"
        >
          <Trash2 :size="17" />
        </button>
      </li>
    </ul>
    <p class="task-storage-note">
      {{
        preview
          ? "预览中的待办不会保存。"
          : "待办保存在当前浏览器；到期提醒仅在页面内显示。"
      }}
    </p>
  </section>
</template>
<style scoped>
.task-heading-actions {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
}
.task-storage-error {
  justify-content: space-between;
}
.task-form-error,
.task-saved-notice {
  margin: 10px 0 0;
  font-size: var(--font-caption);
  line-height: 1.6;
}
.task-form-error {
  color: var(--danger);
}
.task-saved-notice {
  color: var(--success);
}
.task-delete-confirm {
  margin-top: 10px;
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  padding: 10px 12px;
  background: var(--danger-bg);
  border-radius: 6px;
  font-size: var(--font-caption);
}
.confirm-delete {
  color: var(--danger);
}
@media (max-width: 600px) {
  .task-heading-actions {
    align-items: flex-end;
    gap: 8px;
    flex-direction: column;
  }
}
</style>
