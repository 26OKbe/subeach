<script setup lang="ts">
import { ref, watch } from "vue";
import { BookOpen, Smile } from "@lucide/vue";
import AsyncButton from "../feedback/AsyncButton.vue";
const model = defineModel<string>({ required: true });
const props = defineProps<{
  loading: boolean;
  preview: boolean;
  canSend: boolean;
  busyLabel: string;
}>();
const emit = defineEmits<{ send: []; knowledge: [] }>();
const emojisOpen = ref(false);
const textarea = ref<HTMLTextAreaElement>();
watch(
  () => props.loading,
  (loading) => {
    if (loading) emojisOpen.value = false;
  },
);
function keydown(event: KeyboardEvent) {
  if (
    event.key === "Enter" &&
    !event.shiftKey &&
    !event.isComposing &&
    event.keyCode !== 229
  ) {
    event.preventDefault();
    if (!props.loading && props.canSend && model.value.trim()) emit("send");
  }
}
function insertEmoji(emoji: string) {
  const start = textarea.value?.selectionStart ?? model.value.length;
  const end = textarea.value?.selectionEnd ?? start;
  model.value = model.value.slice(0, start) + emoji + model.value.slice(end);
  emojisOpen.value = false;
  textarea.value?.focus();
}
</script>
<template>
  <form class="message-input" @submit.prevent="emit('send')">
    <div class="input-tools">
      <div class="emoji-anchor">
        <button
          type="button"
          title="表情"
          aria-label="选择表情"
          :aria-expanded="emojisOpen"
          :disabled="loading"
          @click="emojisOpen = !emojisOpen"
        >
          <Smile :size="21" />
        </button>
        <div v-if="emojisOpen" class="emoji-picker">
          <button
            v-for="emoji in ['😊', '👍', '🤔', '🙏', '📦', '👌']"
            :key="emoji"
            type="button"
            :aria-label="emoji"
            @click="insertEmoji(emoji)"
          >
            {{ emoji }}
          </button>
        </div>
      </div>
      <button
        type="button"
        title="购物帮助"
        aria-label="查看购物帮助"
        @click="emit('knowledge')"
      >
        <BookOpen :size="21" /></button
      ><span>不输入密码、验证码等私人信息</span>
    </div>
    <label class="sr-only" for="question">输入购物问题</label
    ><textarea
      id="question"
      ref="textarea"
      v-model="model"
      :disabled="loading"
      maxlength="500"
      placeholder="输入消息…"
      @keydown="keydown"
    ></textarea>
    <div class="send-row">
      <small>{{
        preview
          ? "视觉预览，示例内容"
          : loading
            ? busyLabel
            : !canSend
              ? "模型尚未就绪，可刷新模型列表重试"
              : "Enter 发送，Shift + Enter 换行"
      }}</small
      ><AsyncButton
        class="send-button"
        type="submit"
        aria-label="发送"
        :busy="loading"
        busy-label="处理中"
        :disabled="!canSend || !model.trim()"
      >
        发送<span>↵</span>
      </AsyncButton>
    </div>
  </form>
</template>
