<script setup lang="ts">
import { nextTick, ref, watch } from "vue";
import {
  BookOpen,
  ChevronRight,
  ListPlus,
  CircleAlert,
  CircleHelp,
  Check,
  LoaderCircle,
  RotateCcw,
} from "@lucide/vue";
import ProgressNotice from "../feedback/ProgressNotice.vue";
import type { Message } from "../../types/chat";
import type { Source, Choice } from "../../api/client";
const props = defineProps<{
  messages: Message[];
  loading: boolean;
  preview: boolean;
  busy: boolean;
  todoMessageIds: string[];
}>();
defineEmits<{
  source: [source: Source];
  choose: [choice: Choice];
  suggest: [text: string];
  todo: [message: Message];
  retry: [id: string];
}>();
const viewport = ref<HTMLElement>();
watch(
  () => [props.messages.length, props.loading],
  async () => {
    await nextTick();
    if (viewport.value) viewport.value.scrollTop = viewport.value.scrollHeight;
  },
);
</script>
<template>
  <section ref="viewport" class="message-list" aria-live="polite">
    <div
      v-if="messages.length === 0"
      class="chat-welcome"
      :class="{ 'welcome-catalog': !preview }"
    >
      <img src="/assets/subeach-coast.png" alt="" />
      <h1>嗨，这里是 subeach</h1>
      <slot name="products" />
      <p v-if="preview">购物问题，随时聊聊。</p>
      <div class="welcome-suggestions">
        <button
          :disabled="busy"
          @click="$emit('suggest', '我的退款什么时候到账')"
        >
          退款什么时候到账？<ChevronRight :size="14" /></button
        ><button
          :disabled="busy"
          @click="$emit('suggest', '下单后什么时候发货')"
        >
          下单后多久发货？<ChevronRight :size="14" />
        </button>
      </div>
    </div>
    <template v-else
      ><div class="conversation-date">
        {{ preview ? "示例对话" : "本次咨询" }}
      </div>
      <article
        v-for="(message, index) in messages"
        :key="message.id"
        class="chat-message"
        :class="message.role"
      >
        <span
          v-if="message.role === 'assistant'"
          class="message-avatar contact-avatar brand-avatar"
          ><img src="/assets/subeach-logo.png" alt="" /></span
        ><span v-else class="message-avatar user-avatar">我</span>
        <div class="message-column">
          <span v-if="message.role === 'assistant'" class="sender-name"
            >购物客服</span
          >
          <div class="message-bubble">
            <div
              v-if="message.response?.action === 'clarify'"
              class="answer-state warning"
            >
              <CircleHelp :size="14" />需要你补充信息
            </div>
            <div
              v-if="message.response?.action === 'refuse'"
              class="answer-state danger"
            >
              <CircleAlert :size="14" />暂时没有足够依据
            </div>
            <small
              v-if="message.productTitle"
              class="message-product-title"
              :title="message.productTitle"
              >{{ message.productTitle }}</small
            >
            <p>{{ message.text }}</p>
            <button
              v-for="source in message.response?.sources ?? []"
              :key="source.faqId"
              class="source-link"
              @click="$emit('source', source)"
            >
              <BookOpen :size="15" /><span>{{ source.title }}</span
              ><ChevronRight :size="13" />
            </button>
          </div>
          <div
            v-if="message.role === 'user' && message.delivery"
            class="message-delivery"
            :class="message.delivery"
            role="status"
          >
            <template v-if="message.delivery === 'sending'"
              ><LoaderCircle
                :size="13"
                class="feedback-spin"
              />等待回复</template
            >
            <template v-else-if="message.delivery === 'sent'"
              ><Check :size="13" />已收到回复</template
            >
            <template v-else
              ><CircleAlert :size="13" /><span>{{
                message.error || "未收到回复"
              }}</span
              ><button
                :disabled="busy"
                aria-label="重试这条消息"
                @click="$emit('retry', message.id)"
              >
                <RotateCcw :size="13" />重试
              </button></template
            >
          </div>
          <div v-if="preview && index === 1" class="clarification-choices">
            <span>还没有申请</span><span class="picked">已提交申请 ✓</span>
          </div>
          <div
            v-if="
              message.response?.options.length && index === messages.length - 1
            "
            class="clarification-choices"
          >
            <button
              v-for="option in message.response.options"
              :key="option.id"
              :disabled="busy"
              @click="$emit('choose', option)"
            >
              {{ option.label }}
            </button>
          </div>
          <div
            v-if="message.response?.action === 'answer'"
            class="message-footnote"
          >
            <span v-if="message.response.sources.length">{{
              message.response.sources[0]?.sourceType === "product"
                ? "商品目录资料"
                : "演示商店政策"
            }}</span
            ><button
              class="message-todo"
              :aria-label="`加入待办：${message.response.sources[0]?.title ?? '跟进咨询'}`"
              :disabled="todoMessageIds.includes(message.id)"
              @click="$emit('todo', message)"
            >
              <Check
                v-if="todoMessageIds.includes(message.id)"
                :size="14"
              /><ListPlus v-else :size="14" />{{
                todoMessageIds.includes(message.id) ? "已加入待办" : "加入待办"
              }}
            </button>
          </div>
        </div>
      </article>
      <ProgressNotice
        v-if="loading"
        label="正在查找相关说明"
        detail="正在处理本条问题，请稍候。"
    /></template>
  </section>
</template>
