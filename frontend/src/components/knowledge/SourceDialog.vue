<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import { BookOpen, X } from "@lucide/vue";
import type { Source } from "../../api/client";
defineProps<{ source: Source }>();
const emit = defineEmits<{ close: [] }>();
const closeButton = ref<HTMLButtonElement>();
const previousFocus = document.activeElement as HTMLElement | null;
function keydown(event: KeyboardEvent) {
  if (event.key === "Escape") emit("close");
  if (event.key === "Tab") {
    event.preventDefault();
    closeButton.value?.focus();
  }
}
onMounted(() => {
  closeButton.value?.focus();
  window.addEventListener("keydown", keydown);
});
onUnmounted(() => {
  window.removeEventListener("keydown", keydown);
  previousFocus?.focus();
});
</script>
<template>
  <div class="modal-backdrop" @click.self="$emit('close')">
    <section
      class="source-dialog"
      role="dialog"
      aria-modal="true"
      aria-label="知识来源"
    >
      <button
        ref="closeButton"
        class="dialog-close"
        aria-label="关闭来源"
        @click="$emit('close')"
      >
        <X :size="18" /></button
      ><BookOpen :size="27" />
      <h2>{{ source.title }}</h2>
      <p>{{ source.sourceLabel }}</p>
      <dl>
        <dt>知识版本</dt>
        <dd>{{ source.version }}</dd>
        <dt>来源类型</dt>
        <dd>演示商店政策</dd>
      </dl>
    </section>
  </div>
</template>
