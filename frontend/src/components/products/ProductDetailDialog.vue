<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { ExternalLink, X } from "@lucide/vue";
import { api, errorMessage, type Product } from "../../api/client";
import ProductPicture from "./ProductPicture.vue";
const props = withDefaults(
  defineProps<{
    productId: string;
    record?: Product;
    canConsult?: boolean;
    chatBusy?: boolean;
  }>(),
  { canConsult: true },
);
const emit = defineEmits<{ close: []; consult: [product: Product] }>();
const dialog = ref<HTMLDialogElement>();
const product = ref<Product | undefined>(props.record);
const loadError = ref("");
const controller = new AbortController();
const fieldLabels: Record<string, string> = {
  color: "颜色",
  bulletPoints: "商品要点",
};
const additionalAttributes = computed(() =>
  Object.fromEntries(
    Object.entries(product.value?.attributes ?? {}).filter(
      ([key]) => key !== "brand",
    ),
  ),
);
const safeSourceUrl = computed(() => {
  if (!product.value?.sourceUrl) return undefined;
  try {
    const url = new URL(product.value.sourceUrl);
    return ["https:", "http:"].includes(url.protocol) ? url.href : undefined;
  } catch {
    return undefined;
  }
});

async function load() {
  loadError.value = "";
  try {
    product.value = await api.product(props.productId, controller.signal);
  } catch (cause) {
    if (!controller.signal.aborted) loadError.value = errorMessage(cause);
  }
}
function close() {
  dialog.value?.close();
}
onMounted(() => {
  dialog.value?.showModal();
  if (!product.value) void load();
});
onUnmounted(() => controller.abort());
</script>
<template>
  <dialog
    ref="dialog"
    class="product-dialog"
    :aria-label="product?.title || '商品资料'"
    @close="emit('close')"
    @click="
      (event) => {
        if (event.target === dialog) close();
      }
    "
  >
    <button class="dialog-close" aria-label="关闭商品资料" @click="close">
      <X :size="19" />
    </button>
    <div v-if="loadError" class="inline-notice danger" role="alert">
      {{ loadError }}
      <button class="text-button" @click="load">重试加载资料</button>
    </div>
    <p v-else-if="!product" role="status">正在读取商品原始资料…</p>
    <template v-if="product">
      <span class="semantic-tag research"
        >历史商品信息 · {{ product.locale.toUpperCase() }}</span
      >
      <div class="product-summary">
        <ProductPicture
          :product-id="product.id"
          :title="product.title"
          detail
        />
        <div>
          <h2 id="product-title">{{ product.title }}</h2>
          <button
            v-if="canConsult"
            type="button"
            class="primary-button consult-product"
            :disabled="chatBusy"
            @click="emit('consult', product)"
          >
            咨询这件商品
          </button>
        </div>
      </div>
      <dl class="product-attributes">
        <div>
          <dt>品牌</dt>
          <dd>{{ product.brand || "未提供" }}</dd>
        </div>
        <div v-for="(value, key) in additionalAttributes" :key="key">
          <dt>{{ fieldLabels[key] || key }}</dt>
          <dd>{{ value }}</dd>
        </div>
      </dl>
      <h3>原始描述</h3>
      <p class="product-description">
        {{ product.description || "未提供" }}
      </p>
      <div class="product-provenance">
        <strong>资料出处</strong>
        <p>{{ product.sourceDataset }}</p>
        <p>{{ product.snapshotNote }}</p>
        <details>
          <summary>查看数据版本</summary>
          <p>商品标识：{{ product.id }}</p>
          <p>数据版本：{{ product.datasetRevision }}</p>
        </details>
        <a
          v-if="safeSourceUrl"
          :href="safeSourceUrl"
          target="_blank"
          rel="noopener noreferrer"
        >
          查看来源链接<ExternalLink :size="13" />
          <span class="sr-only">（在新窗口打开）</span>
        </a>
      </div>
    </template>
  </dialog>
</template>
<style scoped>
.product-summary {
  display: grid;
  grid-template-columns: minmax(135px, 34%) minmax(0, 1fr);
  align-items: center;
  gap: 20px;
  margin: 16px 0;
}
.product-summary h2 {
  margin: 0 0 12px;
}
.product-summary .consult-product {
  margin: 0;
}
@media (max-width: 550px) {
  .product-summary {
    grid-template-columns: 1fr;
    gap: 10px;
  }
}
</style>
