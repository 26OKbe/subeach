<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from "vue";
import { BookOpen, Columns2, RefreshCw } from "@lucide/vue";
import { api } from "../../api/client";
import type { ComparisonItem, ModelInfo } from "../../api/client";
import AsyncButton from "../feedback/AsyncButton.vue";
import ProgressNotice from "../feedback/ProgressNotice.vue";
import { useFeedback } from "../../composables/useFeedback";
const props = defineProps<{
  models: ModelInfo[];
  modelsLoading: boolean;
  modelsError: string;
}>();
const emit = defineEmits<{ refresh: [] }>();
const { notify, reportError } = useFeedback();
const selected = ref<string[]>([]);
const question = ref("");
const submittedQuestion = ref("");
const results = ref<ComparisonItem[]>([]);
const loading = ref(false);
const error = ref("");
const notice = ref("");
let controller: AbortController | undefined;
let requestSequence = 0;
let disposed = false;
const ready = computed(() =>
  props.models.filter((model) => model.status === "ready"),
);
const failedCount = computed(
  () =>
    results.value.filter((item) => item.status === "error" || !item.response)
      .length,
);
const canCompare = computed(
  () =>
    !loading.value &&
    !props.modelsLoading &&
    !!question.value.trim() &&
    selected.value.length >= 2 &&
    selected.value.length <= 4 &&
    selected.value.every((id) => ready.value.some((model) => model.id === id)),
);
watch(
  [ready, loading],
  ([items, pending]) => {
    if (pending) return;
    selected.value = selected.value.filter((id) =>
      items.some((model) => model.id === id),
    );
    if (!selected.value.length)
      selected.value = items
        .filter((model) => model.id === "bm25")
        .map((model) => model.id);
  },
  { immediate: true },
);
const actions: Record<string, string> = {
  answer: "有依据的回答",
  clarify: "需要补充信息",
  refuse: "暂时无法回答",
  handoff: "人工渠道提示",
};
async function compare() {
  if (!canCompare.value || disposed) return;
  const sequence = ++requestSequence;
  const requestedQuestion = question.value.trim();
  const requestedModels = [...selected.value];
  controller = new AbortController();
  loading.value = true;
  error.value = "";
  notice.value = "";
  results.value = [];
  submittedQuestion.value = requestedQuestion;
  try {
    const result = await api.compare(
      requestedQuestion,
      requestedModels,
      controller.signal,
    );
    if (disposed || sequence !== requestSequence) return;
    results.value = result.items;
    notice.value = result.notice;
    const successful = result.items.filter(
      (item) => item.status === "ok" && item.response,
    ).length;
    if (!successful) {
      error.value = reportError(
        new Error("本次未取得可展示的模型回答，请稍后重试或刷新模型列表。"),
        { title: "模型对照未完成", retry: compare, blocking: true },
      );
    } else if (successful < requestedModels.length) {
      notify(
        `已有 ${successful} 个模型完成对照，其余模型的错误已列在结果中。`,
        "warning",
      );
    } else {
      notify(`${successful} 个模型的对照结果已更新。`, "success");
    }
  } catch (cause) {
    if (disposed || sequence !== requestSequence) return;
    error.value = reportError(cause, {
      title: "模型对照失败",
      retry: compare,
    });
  } finally {
    if (!disposed && sequence === requestSequence) {
      loading.value = false;
      controller = undefined;
    }
  }
}
onUnmounted(() => {
  disposed = true;
  requestSequence++;
  controller?.abort();
});
</script>
<template>
  <section class="compare-page" :aria-busy="loading || modelsLoading">
    <div class="task-heading">
      <div>
        <h1>同一个问题，看看不同模型</h1>
        <p class="compare-description">
          选择 2–4 个已部署模型，比较答案、依据与本次耗时。
        </p>
      </div>
      <AsyncButton
        class="text-button"
        :busy="modelsLoading"
        busy-label="刷新中…"
        :disabled="loading"
        @click="emit('refresh')"
      >
        <RefreshCw v-if="!modelsLoading" :size="15" />刷新模型
      </AsyncButton>
    </div>
    <ProgressNotice
      v-if="modelsLoading && !loading"
      label="正在读取可用模型"
      detail="模型状态更新后即可选择并进行对照。"
    />
    <div
      v-if="modelsError"
      class="inline-notice danger feedback-row"
      role="alert"
    >
      <span>{{ modelsError }}</span>
      <AsyncButton
        class="text-button"
        :busy="modelsLoading"
        :disabled="loading"
        busy-label="重试中…"
        @click="emit('refresh')"
        >重试加载模型</AsyncButton
      >
    </div>
    <div class="model-options">
      <label
        v-for="model in models"
        :key="model.id"
        class="model-option"
        :class="{ unavailable: model.status !== 'ready' }"
        ><input
          v-model="selected"
          type="checkbox"
          :value="model.id"
          :disabled="
            model.status !== 'ready' ||
            loading ||
            modelsLoading ||
            (selected.length >= 4 && !selected.includes(model.id))
          "
        /><span
          ><strong>{{ model.label }}</strong
          ><small
            >{{ model.status === "ready" ? "可用" : "尚未就绪"
            }}{{
              model.stage === "general-faq-probe" ? " · 通用 FAQ 探针" : ""
            }}</small
          ></span
        ></label
      >
    </div>
    <p
      v-if="!modelsLoading && !modelsError && ready.length < 2"
      class="inline-notice info"
    >
      至少两个模型就绪后可进行同题对照。尚未加载的模型不能参与比较。
    </p>
    <p class="comparison-selection" role="status">
      已选择 {{ selected.length }} / 4 个模型
    </p>
    <form class="comparison-form" @submit.prevent="compare">
      <label for="comparison-question">对照问题</label
      ><textarea
        id="comparison-question"
        v-model="question"
        maxlength="500"
        rows="3"
        placeholder="例如：退货需要自己承担运费吗？"
        :disabled="loading"
      ></textarea
      ><AsyncButton
        class="primary-button"
        type="submit"
        :busy="loading"
        busy-label="正在对照…"
        :disabled="!canCompare"
      >
        <Columns2 v-if="!loading" :size="16" />开始对照
      </AsyncButton>
    </form>
    <ProgressNotice
      v-if="loading"
      label="正在获取所选模型的回答"
      detail="本次问题和模型已固定。完成后将显示答案、依据与耗时。"
    />
    <div v-if="error" class="inline-notice danger feedback-row" role="alert">
      <span>{{ error }}</span>
      <AsyncButton
        class="text-button"
        :busy="loading"
        :disabled="!canCompare"
        busy-label="重试中…"
        @click="compare"
        >重试对照</AsyncButton
      >
    </div>
    <p v-if="notice" class="comparison-note">{{ notice }}</p>
    <div
      v-if="failedCount && !error"
      class="inline-notice warning feedback-row"
      role="status"
    >
      <span>{{ failedCount }} 个模型未能完成，其他结果已保留。</span>
      <AsyncButton
        class="text-button"
        :busy="loading"
        :disabled="!canCompare"
        busy-label="正在对照…"
        @click="compare"
        >重新对照</AsyncButton
      >
    </div>
    <h2 v-if="results.length" class="comparison-result-title">
      本次对照：{{ submittedQuestion }}
    </h2>
    <div class="comparison-results">
      <article
        v-for="item in results"
        :key="item.modelId"
        class="comparison-card"
      >
        <header>
          <h2>{{ item.label }}</h2>
          <span
            class="semantic-tag"
            :class="
              item.status === 'error'
                ? 'danger'
                : item.response?.action === 'answer'
                  ? 'success'
                  : item.response?.action === 'clarify'
                    ? 'warning'
                    : 'info'
            "
            >{{
              item.status === "error"
                ? "未能完成"
                : actions[item.response?.action ?? ""]
            }}</span
          >
        </header>
        <p
          v-if="item.status === 'error' || !item.response"
          class="comparison-answer"
        >
          {{ item.error || "该模型暂时未能返回回答，请稍后重试。" }}
        </p>
        <template v-if="item.response"
          ><p class="comparison-answer">{{ item.response.answer }}</p>
          <div v-if="item.response.options.length" class="comparison-choices">
            <span v-for="choice in item.response.options" :key="choice.id">{{
              choice.label
            }}</span>
          </div>
          <p
            v-for="source in item.response.sources"
            :key="source.faqId"
            class="comparison-source"
          >
            <BookOpen :size="14" />{{ source.title }} · {{ source.version }}
          </p>
          <footer>
            <span>本次 {{ item.response.latencyMs }} ms</span
            ><span>{{ item.response.knowledgeVersion }}</span>
          </footer></template
        >
      </article>
    </div>
    <p class="task-storage-note">
      同题对照用于观察具体案例；单次耗时不是正式
      benchmark。实验中心使用固定数据集与统一候选库展示离线结果。
    </p>
  </section>
</template>

<style scoped>
.feedback-row {
  justify-content: space-between;
  flex-wrap: wrap;
}
.feedback-row > span {
  flex: 1 1 220px;
}
.comparison-selection {
  color: var(--text-secondary);
  font-size: var(--font-caption);
}
.comparison-result-title {
  margin: 20px 0 12px;
  font-size: var(--font-title);
  font-weight: var(--weight-semibold);
  overflow-wrap: anywhere;
}
</style>
