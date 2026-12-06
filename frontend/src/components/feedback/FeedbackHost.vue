<script setup lang="ts">
import { nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { Check, CircleAlert, Info, RotateCcw, X } from "@lucide/vue";
import { useFeedback } from "../../composables/useFeedback";
import AsyncButton from "./AsyncButton.vue";
const { toasts, dialog, retrying, dismissToast, dismissDialog, retryDialog } =
  useFeedback();
const panel = ref<HTMLElement>();
let previousFocus: HTMLElement | null = null;
watch(dialog, async (value, previous) => {
  if (value) {
    if (!previous) previousFocus = document.activeElement as HTMLElement | null;
    await nextTick();
    const initialFocus =
      panel.value?.querySelector<HTMLButtonElement>(".feedback-retry") ??
      panel.value?.querySelector<HTMLButtonElement>("button");
    initialFocus?.focus();
  } else if (previousFocus?.isConnected) previousFocus.focus();
});
function keydown(event: KeyboardEvent) {
  if (!dialog.value) return;
  if (event.key === "Escape") {
    event.preventDefault();
    event.stopImmediatePropagation();
    dismissDialog();
  }
  if (event.key === "Tab") {
    const elements = [
      ...(panel.value?.querySelectorAll<HTMLButtonElement>(
        "button:not(:disabled)",
      ) ?? []),
    ];
    if (!elements.length) return;
    const first = elements[0]!;
    const last = elements[elements.length - 1]!;
    if (
      event.shiftKey &&
      (document.activeElement === first ||
        !panel.value?.contains(document.activeElement))
    ) {
      event.preventDefault();
      last.focus();
    } else if (
      !event.shiftKey &&
      (document.activeElement === last ||
        !panel.value?.contains(document.activeElement))
    ) {
      event.preventDefault();
      first.focus();
    }
  }
}
onMounted(() => window.addEventListener("keydown", keydown, true));
onUnmounted(() => window.removeEventListener("keydown", keydown, true));
</script>
<template>
  <Teleport to="body">
    <div
      class="feedback-toasts"
      aria-live="polite"
      aria-relevant="additions text"
    >
      <div
        v-for="toast in toasts"
        :key="toast.id"
        class="feedback-toast"
        :class="toast.tone"
        role="status"
      >
        <Check v-if="toast.tone === 'success'" :size="18" aria-hidden="true" />
        <CircleAlert
          v-else-if="toast.tone === 'warning'"
          :size="18"
          aria-hidden="true"
        />
        <Info v-else :size="18" aria-hidden="true" />
        <span>{{ toast.message }}</span
        ><button
          type="button"
          aria-label="关闭操作提示"
          @click="dismissToast(toast.id)"
        >
          <X :size="16" />
        </button>
      </div>
    </div>
    <div
      v-if="dialog"
      class="modal-backdrop feedback-backdrop"
      @click.self="dismissDialog"
    >
      <section
        ref="panel"
        class="feedback-dialog"
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="feedback-title"
        aria-describedby="feedback-description"
      >
        <button
          type="button"
          class="dialog-close"
          aria-label="关闭错误提示"
          @click="dismissDialog"
        >
          <X :size="18" />
        </button>
        <span class="feedback-error-icon"><CircleAlert :size="24" /></span>
        <h2 id="feedback-title">{{ dialog.title }}</h2>
        <p id="feedback-description">{{ dialog.message }}</p>
        <div class="feedback-dialog-actions">
          <button
            type="button"
            class="feedback-secondary"
            @click="dismissDialog"
          >
            {{ dialog.retry ? "稍后再试" : "知道了" }}
          </button>
          <AsyncButton
            v-if="dialog.retry"
            class="primary-button feedback-retry"
            :busy="retrying"
            busy-label="正在重试"
            @click="retryDialog"
            ><RotateCcw :size="16" />重试</AsyncButton
          >
        </div>
      </section>
    </div>
  </Teleport>
</template>
