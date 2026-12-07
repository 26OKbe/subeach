<script setup lang="ts">
import { FlaskConical, RefreshCw } from "@lucide/vue";
import { computed } from "vue";
import AsyncButton from "../feedback/AsyncButton.vue";
import ProgressNotice from "../feedback/ProgressNotice.vue";
import ModelSeedSummary from "./ModelSeedSummary.vue";
import type {
  Experiments,
  OnlineLatency,
  ExperimentCollection,
} from "../../api/client";
const props = defineProps<{
  data: Experiments;
  loading: boolean;
  latency?: OnlineLatency;
  collections: ExperimentCollection[];
  selectedCollection: string;
}>();
const emit = defineEmits<{ refresh: []; collection: [id: string] }>();
const offlineError = computed(() =>
  ["unavailable", "error", "failed"].includes(props.data.status)
    ? props.data.message || "离线实验结果暂时无法读取，请重试。"
    : "",
);
const latencyError = computed(() =>
  props.latency &&
  ["unavailable", "error", "failed"].includes(props.latency.status)
    ? props.latency.message || "在线延迟记录暂时无法读取，请重试。"
    : "",
);
const isProduct = computed(
  () =>
    props.data.stage?.startsWith("product-") ||
    props.data.candidateProtocol === "per-query-judged",
);
const primaryMetric = computed(() =>
  isProduct.value ? "分级相关性 · nDCG@10" : "首位命中率 · Recall@1",
);
const number = (value: number | null | undefined, digits = 3) =>
  value === null || value === undefined || !Number.isFinite(value)
    ? "—"
    : value.toFixed(digits);
const percent = (value: number | null) =>
  value === null || !Number.isFinite(value)
    ? "—"
    : `${(value * 100).toFixed(1)}%`;
</script>
<template>
  <section class="benchmark-page" :aria-busy="loading">
    <div class="task-heading">
      <div>
        <h1>模型 Benchmark</h1>
        <p>相同查询、相同候选库，比较检索质量与运行开销。</p>
        <a class="text-button" href="/esci-tests/"
          >查看商品测试集与逐题排序 →</a
        >
      </div>
      <AsyncButton
        class="text-button"
        :busy="loading"
        busy-label="刷新中…"
        @click="emit('refresh')"
      >
        <RefreshCw v-if="!loading" :size="15" />刷新结果
      </AsyncButton>
    </div>
    <label class="experiment-collection"
      >实验数据集<select
        aria-label="实验数据集"
        :value="selectedCollection"
        :disabled="loading"
        @change="
          $emit('collection', ($event.target as HTMLSelectElement).value)
        "
      >
        <option v-for="item in collections" :key="item.id" :value="item.id">
          {{ item.label
          }}{{
            item.id.endsWith("-test")
              ? " · 本地保留测试"
              : item.stage === "product-search-development"
                ? " · 开发集"
                : ""
          }}
        </option>
      </select></label
    >
    <ProgressNotice
      v-if="loading"
      label="正在读取实验结果"
      :detail="
        data.runs.length || latency?.runs.length
          ? '更新完成前保留上次加载的数据。'
          : '正在读取离线指标与延迟记录，请稍候。'
      "
    />
    <div
      v-if="offlineError"
      class="inline-notice danger experiment-feedback-row"
      role="alert"
    >
      <span>{{ offlineError }}</span>
      <AsyncButton
        class="text-button"
        :busy="loading"
        busy-label="重试中…"
        @click="emit('refresh')"
        >重新读取实验结果</AsyncButton
      >
    </div>
    <p v-if="data.status === 'training'" class="inline-notice warning">
      训练进行中；这里只列出已完成的实验，不能据此确定最终排名。
    </p>
    <div
      v-if="
        data.stage === 'general-faq-probe' || data.status === 'probe-complete'
      "
      class="inline-notice warning"
    >
      <span
        ><strong>开发集探针</strong> ·
        当前结果用于检查训练与评测流程，不是最终电商测试成绩。</span
      >
    </div>
    <div
      v-if="data.stage && data.stage !== 'general-faq-probe'"
      class="inline-notice info"
    >
      <span
        >{{
          ["test", "heldout", "local-heldout"].includes(
            data.dataset?.split ?? "",
          )
            ? "独立保留集评测"
            : "开发集实验"
        }}
        ·
        {{
          isProduct
            ? "真实商品候选排序，与客服 FAQ 的评测任务不同。"
            : "扩量 FAQ 检索；与初始探针使用不同数据和候选库。"
        }}</span
      >
    </div>
    <p
      v-if="!offlineError && (data.message || data.notice)"
      class="benchmark-notice"
    >
      {{ data.notice ?? data.message }}
    </p>
    <p v-if="isProduct" class="benchmark-notice">
      nDCG 衡量分级相关性排序；Hit@1 衡量首位是否为 Exact，Recall@5 衡量多个
      Exact 商品的召回。不能将商品搜索指标称为客服回答正确率。
      <template v-if="data.meanCandidates"
        >每题在已标注候选列表内排序，平均
        {{ number(data.meanCandidates, 1) }} 件。</template
      >
    </p>
    <template v-if="data.runs.length"
      ><dl v-if="data.dataset" class="benchmark-dataset">
        <div>
          <dt>数据集</dt>
          <dd>{{ data.dataset.name }}</dd>
        </div>
        <div>
          <dt>数据划分</dt>
          <dd>{{ data.dataset.split }}</dd>
        </div>
        <div>
          <dt>查询数</dt>
          <dd>{{ data.dataset.queryCount }}</dd>
        </div>
        <div>
          <dt>{{ isProduct ? "语料中的商品数" : "统一候选库" }}</dt>
          <dd>{{ data.dataset.corpusCount }} 条</dd>
        </div>
      </dl>
      <ModelSeedSummary
        v-if="data.methodSummary?.length"
        :items="data.methodSummary"
      />
      <div class="benchmark-table-wrap">
        <table class="benchmark-table">
          <caption>
            实际运行结果；缺失字段显示为 —
          </caption>
          <thead>
            <tr>
              <th scope="col">模型</th>
              <th scope="col">{{ isProduct ? "Hit@1" : "Recall@1" }}</th>
              <th scope="col">Recall@5</th>
              <th scope="col">MRR@10</th>
              <th scope="col">nDCG@10</th>
              <th scope="col">查询耗时</th>
              <th scope="col">评测设备</th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="run in data.runs" :key="run.modelId">
              <th scope="row">
                {{ run.label
                }}<small v-if="run.parameters"
                  >{{ number(run.parameters / 1000000, 1) }}M 参数</small
                >
              </th>
              <td>
                {{
                  percent(
                    isProduct
                      ? (run.exactHitAt1 ?? run.hitAt1 ?? null)
                      : run.recallAt1,
                  )
                }}
              </td>
              <td>{{ percent(run.recallAt5) }}</td>
              <td>{{ number(run.mrrAt10) }}</td>
              <td>{{ number(run.ndcgAt10) }}</td>
              <td>{{ number(run.meanQueryLatencyMs, 1) }} ms</td>
              <td>{{ run.device ?? "—" }}</td>
            </tr>
          </tbody>
        </table>
      </div>
      <div class="metric-bars" :aria-label="primaryMetric">
        <h2>{{ primaryMetric }}</h2>
        <div v-for="run in data.runs" :key="run.modelId" class="metric-row">
          <span>{{ run.label }}</span>
          <div>
            <i
              :style="{
                width: `${Math.max(0, Math.min(1, (isProduct ? run.ndcgAt10 : run.recallAt1) ?? 0)) * 100}%`,
              }"
            ></i>
          </div>
          <strong>{{
            isProduct ? number(run.ndcgAt10) : percent(run.recallAt1)
          }}</strong>
        </div>
      </div>
      <p class="task-storage-note">
        只有评测设备、批量大小、序列长度和计时范围一致时，延迟才能直接比较。离线
        基准与在线展示库是不同语料。
      </p></template
    >
    <div v-else-if="!loading && !offlineError" class="benchmark-empty">
      <FlaskConical :size="34" />
      <h2>还没有可展示的实验结果</h2>
      <p>训练完成后读取真实指标，不展示预填成绩。</p>
      <div class="model-roadmap">
        <span class="semantic-tag info">BM25 参照</span
        ><span class="semantic-tag research">现代 Transformer 从零训练</span
        ><span class="semantic-tag success">预训练模型领域微调</span
        ><span class="semantic-tag warning">蒸馏与决策消融</span>
      </div>
    </div>
    <section v-if="latency || loading" class="online-benchmark">
      <h2>开发机 CPU 延迟 · 首轮模型</h2>
      <div
        v-if="latencyError"
        class="inline-notice danger experiment-feedback-row"
        role="alert"
      >
        <span>{{ latencyError }}</span>
        <AsyncButton
          class="text-button"
          :busy="loading"
          busy-label="重试中…"
          @click="emit('refresh')"
          >重新读取延迟记录</AsyncButton
        >
      </div>
      <p v-if="latency?.notice" class="benchmark-notice">
        {{ latency.notice }}
      </p>
      <template v-if="latency?.runs.length">
        <p v-if="latency.benchmark" class="latency-settings">
          {{ latency.benchmark.queryCount }} 个演示问题循环测试 · 每模型
          {{ latency.benchmark.measuredPerModel }} 次正式请求 · 预热
          {{ latency.benchmark.warmupPerModel }} 次 · 并发
          {{ latency.benchmark.concurrency }} · worker
          {{ latency.benchmark.cpuThreads }} 线程
        </p>
        <div class="benchmark-table-wrap">
          <table class="benchmark-table latency-table">
            <caption>
              包含本机 HTTP、Java 编排与 CPU 推理；单位 ms
            </caption>
            <thead>
              <tr>
                <th scope="col">模型</th>
                <th scope="col">平均</th>
                <th scope="col">p50</th>
                <th scope="col">p95</th>
                <th scope="col">成功 / 请求</th>
                <th scope="col">失败</th>
              </tr>
            </thead>
            <tbody>
              <tr v-for="run in latency.runs" :key="run.modelId">
                <th scope="row">{{ run.label }}</th>
                <td>{{ number(run.meanMs, 2) }}</td>
                <td>{{ number(run.p50Ms, 2) }}</td>
                <td>{{ number(run.p95Ms, 2) }}</td>
                <td>{{ run.successfulCount }} / {{ run.measuredCount }}</td>
                <td>
                  <span
                    class="semantic-tag"
                    :class="run.errorCount ? 'danger' : 'success'"
                    >{{ run.errorCount }}</span
                  >
                </td>
              </tr>
            </tbody>
          </table>
        </div>
        <p class="task-storage-note">
          开发机上的 12 条演示 FAQ 测量，与离线检索指标分开展示。
        </p>
      </template>
      <p v-else-if="loading" class="benchmark-notice" role="status">
        正在读取延迟记录…
      </p>
      <div v-else-if="!latencyError" class="latency-empty">
        <strong>暂无已记录的在线延迟</strong>
        <p>{{ latency?.message || "测量完成后会在这里显示真实耗时。" }}</p>
      </div>
    </section>
  </section>
</template>

<style scoped>
.experiment-feedback-row {
  justify-content: space-between;
  flex-wrap: wrap;
}
.experiment-feedback-row > span {
  flex: 1 1 220px;
}
.latency-empty {
  border: 1px dashed var(--border);
  border-radius: 6px;
  padding: 18px;
  color: var(--text-secondary);
  font-size: var(--font-body);
}
.latency-empty strong {
  color: var(--text);
  font-weight: var(--weight-medium);
}
.latency-empty p {
  margin-bottom: 0;
}
</style>
