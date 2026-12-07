<script setup lang="ts">
import { Box, X } from "@lucide/vue";
import type { Product } from "../../api/client";
defineProps<{
  product: Pick<Product, "id" | "title">;
  busy: boolean;
  canSend: boolean;
}>();
defineEmits<{ clear: []; ask: [question: string]; details: [] }>();
const questions = [
  "介绍一下这件商品",
  "这件商品是什么颜色？",
  "这件商品是什么品牌？",
];
</script>
<template>
  <section class="consult-context" aria-label="当前咨询商品">
    <div class="consult-title">
      <Box :size="16" aria-hidden="true" /><strong>咨询商品</strong
      ><button
        class="context-item"
        :title="product.title"
        @click="$emit('details')"
      >
        {{ product.title }}</button
      ><button
        class="clear-product"
        :disabled="busy"
        aria-label="取消商品选择"
        @click="$emit('clear')"
      >
        <X :size="16" />
      </button>
    </div>
    <div class="consult-questions">
      <button
        v-for="question in questions"
        :key="question"
        :disabled="!canSend || busy"
        @click="$emit('ask', question)"
      >
        {{ question }}
      </button>
    </div>
  </section>
</template>
<style scoped>
.consult-context {
  padding: 9px clamp(14px, 3vw, 38px);
  background: #f1f7fc;
  border-top: 1px solid #d9e6f1;
  flex: none;
}
.consult-title,
.consult-questions {
  display: flex;
  align-items: center;
  gap: 7px;
  min-width: 0;
}
.consult-title {
  color: var(--info);
}
.consult-title > svg,
.consult-title strong,
.clear-product {
  flex: none;
}
.consult-title strong {
  font-size: var(--font-caption);
  font-weight: 600;
}
.context-item {
  display: block;
  overflow: hidden;
  white-space: nowrap;
  text-overflow: ellipsis;
  text-align: left;
  font-size: var(--font-caption);
  color: var(--text-secondary);
  padding: 2px 0;
  min-width: 0;
}
.clear-product {
  margin-left: auto;
  display: grid;
  place-items: center;
  color: var(--text-secondary);
  width: 24px;
  height: 24px;
}
.consult-questions {
  flex-wrap: wrap;
  margin-top: 5px;
  gap: 4px 7px;
}
.consult-questions button {
  padding: 4px 8px;
  border: 1px solid #d3e2ef;
  border-radius: 6px;
  background: #fff;
  font-size: var(--font-caption);
  color: var(--info);
}
</style>
