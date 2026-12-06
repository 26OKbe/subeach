<script setup lang="ts">
import type { MethodSeedSummary, SeedMetricEstimate } from "../../api/client";

defineProps<{ items: MethodSeedSummary[] }>();
const labels: Record<string, string> = {
  "bm25-word": "BM25",
  "bge-en-frozen": "BGE · 冻结",
  "bge-en-finetune": "BGE · 难负例",
  "bge-en-random-neg": "BGE · 随机负例",
  "scratch-modern": "从零方案（含初始化回退）",
};
function estimate(metric: SeedMetricEstimate): string {
  if (!metric.complete || metric.mean === null) return "—";
  const mean = metric.mean.toFixed(4);
  return metric.sample_sd_ddof1 === null
    ? mean
    : `${mean} ± ${metric.sample_sd_ddof1.toFixed(4)}`;
}
</script>

<template>
  <section class="seed-summary" aria-labelledby="seed-summary-title">
    <h2 id="seed-summary-title">多次训练汇总</h2>
    <div class="benchmark-table-wrap">
      <table class="benchmark-table seed-summary-table">
        <caption>
          均值 ± 样本标准差。单次基线只显示得分；未完成全部次数时不汇总。
        </caption>
        <thead>
          <tr>
            <th scope="col">方法</th>
            <th scope="col">完成次数</th>
            <th scope="col">nDCG@10</th>
            <th scope="col">Hit@1</th>
            <th scope="col">MRR@10</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="item in items"
            :key="item.method"
            :data-method="item.method"
          >
            <th scope="row">{{ labels[item.method] ?? item.method }}</th>
            <td>
              <span
                class="semantic-tag"
                :class="
                  item.summary['ndcg@10'].complete ? 'success' : 'warning'
                "
              >
                {{ item.summary["ndcg@10"].observed }} /
                {{ item.summary["ndcg@10"].expected }}
              </span>
            </td>
            <td>{{ estimate(item.summary["ndcg@10"]) }}</td>
            <td>{{ estimate(item.summary["exact_hit@1"]) }}</td>
            <td>{{ estimate(item.summary["exact_mrr@10"]) }}</td>
          </tr>
        </tbody>
      </table>
    </div>
    <p>标准差描述这些训练种子的波动，不是置信区间。各次结果保留在下表。</p>
  </section>
</template>

<style scoped>
.seed-summary {
  margin: 24px 0;
}
.seed-summary h2 {
  font-size: var(--font-title);
  font-weight: var(--weight-semibold);
  margin: 0 0 8px;
}
.seed-summary p {
  font-size: var(--font-caption);
  color: var(--text-secondary);
}
.seed-summary-table td {
  white-space: nowrap;
}
</style>
