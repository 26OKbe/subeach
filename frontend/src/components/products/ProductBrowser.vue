<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { ArrowLeft, ArrowRight, Box, Check, Search } from "@lucide/vue";
import { api } from "../../api/client";
import type { Product, ProductResults, ModelInfo } from "../../api/client";
import { useFeedback } from "../../composables/useFeedback";
import AsyncButton from "../feedback/AsyncButton.vue";
import ProgressNotice from "../feedback/ProgressNotice.vue";

import ProductDetailDialog from "./ProductDetailDialog.vue";
import ProductPicture from "./ProductPicture.vue";
import { useProductCategories } from "../../composables/useProductCategories";
const props = defineProps<{ chatBusy: boolean; initialCategory?: string }>();
defineEmits<{ consult: [product: Product] }>();

interface SearchSnapshot {
  query: string;
  modelId: string;
  modelLabel: string;
  offset: number;
  category: string;
}
interface Comparison {
  id: string;
  label: string;
  status: "pending" | "ok" | "error";
  items?: Product[];
  error?: string;
}

const { notify, reportError } = useFeedback();
const query = ref("");
const loading = ref(false);
const loadingLabel = ref("正在查找商品");
const error = ref("");
const detail = ref<{ id: string; record?: Product }>();
const { categories, categoriesLoading, categoriesFailed, loadCategories } =
  useProductCategories();
const category = ref(props.initialCategory ?? "");
const activeCategory = computed(() =>
  categories.value.find((item) => item.id === category.value),
);
function categoryLabel(id: string) {
  return categories.value.find((item) => item.id === id)?.label ?? "所选品类";
}
const result = ref<ProductResults>();
const submitted = ref<SearchSnapshot>();
const lastSearch = ref<SearchSnapshot>();
const models = ref<ModelInfo[]>([]);
const modelsLoading = ref(false);
const modelsError = ref("");
const modelId = ref("bm25-product");
const comparing = ref(false);
const comparedQuery = ref("");
const comparisonError = ref("");
const comparisons = ref<Comparison[]>([]);
const readyModels = computed(() =>
  models.value.filter((model) => model.status === "ready"),
);
const busy = computed(() => loading.value || comparing.value);
const comparisonCompleted = computed(
  () => comparisons.value.filter((item) => item.status !== "pending").length,
);
const failedComparisons = computed(() =>
  comparisons.value.filter((item) => item.status === "error"),
);
let disposed = false;
let searchController: AbortController | undefined;
let modelsController: AbortController | undefined;
let comparisonController: AbortController | undefined;

async function performSearch(snapshot: SearchSnapshot, announce = true) {
  if (disposed || busy.value || modelsLoading.value) return;
  const request = { ...snapshot };
  const controller = new AbortController();
  searchController = controller;
  lastSearch.value = request;
  loading.value = true;
  loadingLabel.value = request.offset
    ? `正在加载第 ${Math.floor(request.offset / (result.value?.limit || 12)) + 1} 页`
    : "正在查找商品";
  error.value = "";
  try {
    const response = await api.products(
      request.query,
      request.offset,
      request.modelId,
      controller.signal,
      request.category,
    );
    if (
      disposed ||
      controller.signal.aborted ||
      searchController !== controller
    )
      return;
    result.value = response;
    submitted.value = request;
    if (announce) {
      if (response.status === "not-loaded") {
        notify("商品资料尚未准备好，请稍后重新加载。", "info");
      } else if (!response.items.length) {
        notify("搜索完成，没有找到匹配商品。", "info");
      } else {
        notify(`已更新商品结果，本页 ${response.items.length} 件。`);
      }
    }
  } catch (cause) {
    if (
      disposed ||
      controller.signal.aborted ||
      searchController !== controller
    )
      return;
    error.value = reportError(cause, {
      title: "商品资料加载失败",
      retry: () => performSearch(request),
    });
  } finally {
    if (searchController === controller) {
      loading.value = false;
      searchController = undefined;
    }
  }
}

function search(announce = true) {
  if (!readyModels.value.some((model) => model.id === modelId.value)) {
    error.value = "请先刷新模型列表，再选择一个已就绪的检索模型。";
    return;
  }
  return performSearch(
    {
      query: query.value.trim(),
      modelId: modelId.value,
      modelLabel:
        readyModels.value.find((model) => model.id === modelId.value)?.label ??
        modelId.value,
      offset: 0,
      category: category.value,
    },
    announce,
  );
}

function changePage(offset: number) {
  if (!submitted.value) return;
  // Page navigation belongs to the displayed search, not to the editable draft.
  return performSearch({ ...submitted.value, offset });
}

function changeCategory(event: Event) {
  category.value = (event.target as HTMLSelectElement).value;
  if (category.value) modelId.value = "bm25-product";
  query.value = "";
  comparisons.value = [];
  comparedQuery.value = "";
  comparisonError.value = "";
  void search();
}

function retrySearch() {
  if (lastSearch.value) return performSearch(lastSearch.value);
  return search();
}

async function refreshModels(announce = true) {
  if (disposed || modelsLoading.value || busy.value) return;
  modelsLoading.value = true;
  modelsError.value = "";
  const controller = new AbortController();
  modelsController = controller;
  let loaded = false;
  try {
    const response = await api.productModels(controller.signal);
    if (
      disposed ||
      controller.signal.aborted ||
      modelsController !== controller
    )
      return;
    models.value = response.items;
    if (!readyModels.value.some((model) => model.id === modelId.value)) {
      modelId.value = category.value
        ? "bm25-product"
        : (readyModels.value[0]?.id ?? "");
    }
    if (!readyModels.value.length) {
      modelsError.value = "暂时没有已就绪的商品检索模型，请稍后刷新。";
    } else {
      loaded = true;
      if (announce)
        notify(`模型列表已更新，${readyModels.value.length} 个可用。`);
    }
  } catch (cause) {
    if (
      disposed ||
      controller.signal.aborted ||
      modelsController !== controller
    )
      return;
    modelsError.value = reportError(cause, {
      title: "商品模型列表加载失败",
      retry: () => refreshModels(),
    });
  } finally {
    if (modelsController === controller) {
      modelsLoading.value = false;
      modelsController = undefined;
    }
  }
  // Recover the initial catalogue after a successful model-list retry.
  if (loaded && !result.value && !error.value && !disposed) await search(false);
}

function open(product: Product) {
  detail.value = { id: product.id, record: product };
}

async function runComparisons(ids: string[]) {
  if (
    disposed ||
    busy.value ||
    modelsLoading.value ||
    category.value ||
    !ids.length
  )
    return;
  comparing.value = true;
  comparisonError.value = "";
  const controller = new AbortController();
  comparisonController = controller;
  const frozenQuery = comparedQuery.value;
  const targets = comparisons.value.filter((item) => ids.includes(item.id));
  for (const item of targets) {
    item.status = "pending";
    item.error = undefined;
    item.items = undefined;
  }
  const failures: unknown[] = [];
  try {
    await Promise.all(
      targets.map(async (item) => {
        try {
          const response = await api.products(
            frozenQuery,
            0,
            item.id,
            controller.signal,
          );
          if (
            disposed ||
            controller.signal.aborted ||
            comparisonController !== controller
          )
            return;
          if (response.status === "not-loaded")
            throw new Error("商品资料尚未准备好，请稍后重试。");
          item.items = response.items.slice(0, 3);
          item.status = "ok";
        } catch (cause) {
          if (
            disposed ||
            controller.signal.aborted ||
            comparisonController !== controller
          )
            return;
          item.status = "error";
          item.error =
            cause instanceof Error ? cause.message : "检索失败，请重试。";
          failures.push(cause);
        }
      }),
    );
    if (
      disposed ||
      controller.signal.aborted ||
      comparisonController !== controller
    )
      return;
    if (failedComparisons.value.length) {
      comparisonError.value = `${failedComparisons.value.length} 个模型检索失败，成功结果已保留。`;
      if (failures.length) {
        reportError(failures[0], {
          title: "部分商品模型检索失败",
          retry: retryFailedComparisons,
          blocking: comparisons.value.every((item) => item.status === "error"),
        });
        if (comparisons.value.some((item) => item.status === "ok")) {
          notify(
            "部分模型暂时不可用，成功结果已保留，可单独重试失败项。",
            "warning",
          );
        }
      } else {
        notify("本次重试已完成，其他失败模型仍可继续重试。", "warning");
      }
    } else {
      notify("商品模型对照已更新。");
    }
  } finally {
    if (comparisonController === controller) {
      comparing.value = false;
      comparisonController = undefined;
    }
  }
}

function compare() {
  if (disposed || busy.value || modelsLoading.value) return;
  const text = query.value.trim();
  if (!text || readyModels.value.length < 2) return;
  comparedQuery.value = text;
  comparisons.value = readyModels.value.slice(0, 4).map((model) => ({
    id: model.id,
    label: model.label,
    status: "pending",
  }));
  return runComparisons(comparisons.value.map((item) => item.id));
}

function retryFailedComparisons() {
  return runComparisons(failedComparisons.value.map((item) => item.id));
}

onMounted(() => refreshModels(false));
onUnmounted(() => {
  disposed = true;
  searchController?.abort();
  modelsController?.abort();
  comparisonController?.abort();
});
</script>

<template>
  <section class="product-page">
    <div class="task-heading">
      <div>
        <h1>真实商品资料</h1>
        <p>查找公开数据集中的商品，查看原始属性和出处。</p>
      </div>
      <a class="text-button" href="/esci-tests/">浏览完整商品测试集 →</a>
    </div>
    <p class="product-context">历史商品资料，未收录实时价格与库存。</p>
    <div class="category-bar">
      <label
        >商品品类
        <select
          :value="category"
          :disabled="
            busy || modelsLoading || categoriesLoading || !categories.length
          "
          @change="changeCategory"
          aria-label="商品品类"
        >
          <option value="">全部品类</option>
          <option v-for="item in categories" :key="item.id" :value="item.id">
            {{ item.label }}
          </option>
        </select>
      </label>
      <button
        v-if="activeCategory?.featuredId"
        class="text-button"
        type="button"
        @click="detail = { id: activeCategory.featuredId }"
      >
        查看本类推荐
      </button>
      <small v-if="category">类内使用关键词检索</small>
      <span v-if="categoriesFailed" role="status"
        >品类暂未加载
        <button class="text-button" @click="loadCategories">
          重试品类
        </button></span
      >
    </div>
    <form
      class="product-search"
      :aria-busy="loading"
      @submit.prevent="search()"
    >
      <label>
        <Search :size="18" />
        <input
          v-model="query"
          maxlength="200"
          aria-label="搜索真实商品"
          placeholder="输入英文商品名、品牌或关键词"
          :disabled="busy"
        />
      </label>
      <select
        v-model="modelId"
        aria-label="商品检索模型"
        :disabled="busy || modelsLoading || !readyModels.length || !!category"
      >
        <option v-if="!models.length" :value="modelId">
          {{ modelsLoading ? "正在加载模型…" : "暂无可用模型" }}
        </option>
        <option
          v-for="model in models"
          :key="model.id"
          :value="model.id"
          :disabled="model.status !== 'ready'"
        >
          {{ model.label }}{{ model.status === "ready" ? "" : " · 未就绪" }}
        </option>
      </select>
      <AsyncButton
        class="primary-button"
        type="submit"
        :busy="loading"
        busy-label="正在查找…"
        :disabled="comparing || modelsLoading || !readyModels.length"
        >搜索商品</AsyncButton
      >
    </form>
    <div class="product-compare-actions">
      <AsyncButton
        class="text-button"
        :busy="comparing"
        busy-label="正在对照…"
        :disabled="
          loading ||
          modelsLoading ||
          !query.trim() ||
          readyModels.length < 2 ||
          !!category
        "
        @click="compare"
        >同题对比已就绪模型</AsyncButton
      >
      <AsyncButton
        class="text-button"
        :busy="modelsLoading"
        busy-label="正在刷新…"
        :disabled="busy"
        @click="refreshModels()"
        >刷新模型列表</AsyncButton
      >
      <span
        >{{ modelsError && models.length ? "上次加载：" : ""
        }}{{ readyModels.length }} 个模型已就绪</span
      >
    </div>
    <ProgressNotice
      v-if="modelsLoading"
      label="正在加载商品模型"
      detail="模型状态更新后即可搜索。"
    />
    <div
      v-if="modelsError"
      class="inline-notice danger product-feedback"
      role="alert"
    >
      <span>{{ modelsError }}</span>
      <AsyncButton
        class="text-button"
        :busy="modelsLoading"
        :disabled="busy"
        @click="refreshModels()"
        >重试加载模型</AsyncButton
      >
    </div>
    <ProgressNotice
      v-if="loading"
      :label="loadingLabel"
      :detail="
        result
          ? '以下仍显示上次结果，完成后会更新。'
          : '完成后将在这里显示商品。'
      "
    />
    <section
      v-if="comparisons.length"
      class="product-comparison"
      aria-label="商品模型对比"
      :aria-busy="comparing"
    >
      <h2>“{{ comparedQuery }}” 的前 3 条候选</h2>
      <p>同一展示库、同一输入。此处用于检查排序，相关性指标请查看实验页。</p>
      <ProgressNotice
        v-if="comparing"
        label="正在对照商品模型"
        :detail="`已完成 ${comparisonCompleted} / ${comparisons.length} 个模型，结果会逐项显示。`"
      />
      <div
        v-if="comparisonError"
        class="inline-notice danger product-feedback"
        role="alert"
      >
        <span>{{ comparisonError }}</span>
        <AsyncButton
          class="text-button"
          :busy="comparing"
          :disabled="loading || modelsLoading"
          @click="retryFailedComparisons"
          >重试失败模型</AsyncButton
        >
      </div>
      <div class="product-comparison-grid">
        <article
          v-for="item in comparisons"
          :key="item.id"
          :aria-busy="item.status === 'pending'"
        >
          <h3>{{ item.label }}</h3>
          <p
            v-if="item.status === 'pending'"
            class="product-pending"
            role="status"
          >
            正在检索…
          </p>
          <div v-else-if="item.status === 'error'" class="inline-notice danger">
            <p role="alert">{{ item.error }}</p>
            <AsyncButton
              class="text-button"
              :disabled="busy || modelsLoading"
              @click="runComparisons([item.id])"
              >重试此模型</AsyncButton
            >
          </div>
          <template v-else>
            <p class="product-complete">
              <Check :size="14" aria-hidden="true" />检索完成
            </p>
            <ol>
              <li v-for="product in item.items" :key="product.id">
                <button @click="open(product)">{{ product.title }}</button>
              </li>
            </ol>
            <p v-if="!item.items?.length">没有返回匹配商品</p>
          </template>
        </article>
      </div>
    </section>
    <div
      v-if="error"
      class="inline-notice danger product-feedback"
      role="alert"
    >
      <span
        >{{ error }}{{ result ? " 以下仍为上次成功加载的结果。" : "" }}</span
      >
      <AsyncButton
        class="text-button"
        :busy="loading"
        :disabled="comparing || modelsLoading"
        @click="retrySearch"
        >重试加载商品</AsyncButton
      >
    </div>
    <div v-if="result" class="product-result-heading">
      <span>
        资料库 {{ result.catalogTotal }} 件 ·
        {{
          result.resultKind === "ranked-candidates" ? "返回候选" : "本次匹配"
        }}
        {{ result.total }} 件
      </span>
      <span class="semantic-tag info">{{ result.searchMethod }}</span>
    </div>
    <p v-if="submitted" class="product-result-context" role="status">
      当前结果：{{
        submitted.category ? categoryLabel(submitted.category) : "全部商品"
      }}
      <template v-if="submitted.query"> · “{{ submitted.query }}”</template> ·
      {{ submitted.modelLabel }}
    </p>
    <div v-if="!loading && result?.status === 'not-loaded'" class="task-empty">
      <Box :size="30" /><strong>商品资料正在准备</strong>
      <p>完成来源与字段核验后才会显示真实商品。</p>
      <AsyncButton
        class="text-button"
        :disabled="busy || modelsLoading"
        @click="retrySearch"
      >
        重新加载商品
      </AsyncButton>
    </div>
    <div
      v-else-if="!loading && result && !result.items.length"
      class="task-empty"
    >
      <Search :size="28" /><strong>没有找到匹配的商品</strong>
      <p>试试更短的英文商品名或品牌。</p>
    </div>
    <div
      v-if="result?.items.length"
      class="product-grid"
      :class="{ 'product-results-pending': loading }"
      :aria-busy="loading"
    >
      <button
        v-for="product in result.items"
        :key="product.id"
        class="product-card"
        :disabled="loading"
        @click="open(product)"
      >
        <ProductPicture
          class="catalog-picture"
          :product-id="product.id"
          :title="product.title"
        />
        <span class="product-brand"
          ><Box :size="16" />{{ product.brand || "品牌未提供" }}</span
        >
        <strong>{{ product.title }}</strong>
        <p>
          {{ product.description || "数据集未提供详细描述，请查看已有属性。" }}
        </p>
        <span class="product-card-footer"
          ><span>原始商品资料</span><ArrowRight :size="16"
        /></span>
      </button>
    </div>
    <div
      v-if="result && result.total > result.limit"
      class="product-pagination"
    >
      <AsyncButton
        class="text-button"
        :disabled="busy || modelsLoading || result.offset === 0"
        @click="changePage(Math.max(0, result.offset - result.limit))"
        ><ArrowLeft :size="15" />上一页</AsyncButton
      >
      <span
        >{{ Math.floor(result.offset / result.limit) + 1 }} /
        {{ Math.ceil(result.total / result.limit) }}</span
      >
      <AsyncButton
        class="text-button"
        :disabled="
          busy || modelsLoading || result.offset + result.limit >= result.total
        "
        @click="changePage(result.offset + result.limit)"
        >下一页<ArrowRight :size="15"
      /></AsyncButton>
    </div>
    <p v-if="result" class="task-storage-note">{{ result.notice }}</p>
    <ProductDetailDialog
      v-if="detail"
      :product-id="detail.id"
      :record="detail.record"
      :chat-busy="chatBusy"
      @close="detail = undefined"
      @consult="$emit('consult', $event)"
    />
  </section>
</template>

<style scoped>
.category-bar,
.category-bar label {
  display: flex;
  align-items: center;
  gap: 8px;
}
.category-bar {
  flex-wrap: wrap;
  margin: 14px 0 10px;
  font-size: var(--font-body);
}
.category-bar label {
  font-weight: var(--weight-semibold);
}
.category-bar small,
.category-bar span {
  font-size: var(--font-caption);
  color: var(--text-secondary);
}
.category-bar select {
  border: 1px solid #dbe3ec;
  border-radius: 6px;
  padding: 6px 9px;
  font: inherit;
  color: var(--text);
  background: white;
}
.product-card {
  display: grid;
  grid-template-columns: clamp(84px, 24%, 130px) minmax(0, 1fr);
  gap: 3px 14px;
}
.catalog-picture {
  grid-column: 1;
  grid-row: 1 / span 4;
  align-self: center;
  --picture-height: 118px;
}
.product-card > :not(.catalog-picture) {
  grid-column: 2;
}
.product-feedback {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 8px;
}
.product-result-context,
.product-pending {
  color: var(--text-secondary);
  font-size: var(--font-caption);
  overflow-wrap: anywhere;
}
.product-complete {
  display: flex;
  align-items: center;
  gap: 5px;
  color: var(--success);
  font-size: var(--font-caption);
}
.product-results-pending {
  opacity: 0.6;
}
.product-comparison-grid article[aria-busy="true"] {
  border-color: var(--blue);
}
</style>
