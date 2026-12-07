<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from "vue";
import {
  ArrowLeft,
  ArrowUpRight,
  ChevronLeft,
  ChevronRight,
  Search,
} from "@lucide/vue";
import {
  loadManifest,
  loadBenchmarks,
  loadIndex,
  loadChunk,
  readCandidates,
  markets,
} from "../../api/esciTests";
import type {
  Candidate,
  Entry,
  Label,
  Market,
  Totals,
} from "../../api/esciTests";
import { useFeedback } from "../../composables/useFeedback";
import FeedbackHost from "../feedback/FeedbackHost.vue";
import FullCatalog from "./FullCatalog.vue";
import "../../feedback.css";

const feedback = useFeedback();
const manifest = shallowRef<Record<Market, Totals>>();
const manifestError = ref(false);
let manifestRequest: AbortController | undefined;
async function refreshManifest() {
  manifestRequest?.abort();
  const request = (manifestRequest = new AbortController());
  manifestError.value = false;
  try {
    const data = await loadManifest(request.signal);
    if (!request.signal.aborted) manifest.value = data;
  } catch {
    if (!request.signal.aborted) {
      manifestError.value = true;
      feedback.reportError(new Error("测试集目录暂时无法读取。"), {
        title: "目录加载失败",
        retry: refreshManifest,
        blocking: true,
      });
    }
  }
}
onMounted(refreshManifest);
onBeforeUnmount(() => manifestRequest?.abort());
const benchmarks = shallowRef<Awaited<ReturnType<typeof loadBenchmarks>>>({});
const benchmarkStatus = ref<"loading" | "error" | "ready">("loading");
let benchmarkRequest: AbortController | undefined;
async function refreshBenchmarks() {
  benchmarkRequest?.abort();
  const request = (benchmarkRequest = new AbortController());
  benchmarkStatus.value = "loading";
  try {
    const data = await loadBenchmarks(request.signal);
    if (!request.signal.aborted) {
      benchmarks.value = data;
      benchmarkStatus.value = "ready";
    }
  } catch {
    if (!request.signal.aborted) benchmarkStatus.value = "error";
  }
}
onMounted(refreshBenchmarks);
onBeforeUnmount(() => benchmarkRequest?.abort());

const market = ref<Market>("us");
const mode = ref<"queries" | "catalog">("queries");
const index = shallowRef<Entry[]>([]);
const indexLoading = ref(false);
const indexError = ref(false);
const indexRetry = ref(0);
const search = ref("");
const page = ref(1);
const pageSize = 12;
const activeId = ref<number>();
const detailArea = ref<HTMLElement>();
const filtered = computed(() => {
  const term = search.value.trim().toLocaleLowerCase();
  if (/^#\d+$/.test(term))
    return index.value.filter((row) => String(row[0]) === term.slice(1));
  return term
    ? index.value.filter(
        ([id, query]) =>
          String(id).includes(term) || query.toLocaleLowerCase().includes(term),
      )
    : index.value;
});
const pages = computed(() =>
  Math.max(1, Math.ceil(filtered.value.length / pageSize)),
);
const visible = computed(() =>
  filtered.value.slice((page.value - 1) * pageSize, page.value * pageSize),
);
const selected = computed(
  () =>
    visible.value.find((row) => row[0] === activeId.value) ?? visible.value[0],
);
function openExample(id: number) {
  mode.value = "queries";
  search.value = "#" + id;
  page.value = 1;
}
watch(search, () => {
  page.value = 1;
  activeId.value = undefined;
});
watch(
  [market, manifest, indexRetry],
  async ([locale, totals], _, onCleanup) => {
    index.value = [];
    search.value = "";
    page.value = 1;
    activeId.value = undefined;
    indexError.value = false;
    if (!totals) return;
    const request = new AbortController();
    onCleanup(() => request.abort());
    indexLoading.value = true;
    try {
      const rows = await loadIndex(
        locale,
        totals[locale].queries,
        request.signal,
      );
      if (!request.signal.aborted) index.value = rows;
    } catch {
      if (!request.signal.aborted) indexError.value = true;
    } finally {
      if (!request.signal.aborted) indexLoading.value = false;
    }
  },
);
function jump(event: Event) {
  const input = event.target as HTMLInputElement;
  const number = Math.trunc(input.valueAsNumber);
  if (Number.isFinite(number))
    page.value = Math.max(1, Math.min(pages.value, number));
  input.value = String(page.value);
}
async function select(id: number) {
  activeId.value = id;
  if (window.matchMedia("(max-width: 760px)").matches) {
    await nextTick();
    detailArea.value?.scrollIntoView({ block: "start" });
  }
}

const candidates = shallowRef<Candidate[]>([]);
const detailLoading = ref(false);
const detailError = ref(false);
const detailRetry = ref(0);
let cached:
  | { locale: Market; chunk: Entry[3]; data: Record<string, unknown> }
  | undefined;
watch([selected, market, detailRetry], async ([row, locale], _, onCleanup) => {
  candidates.value = [];
  detailError.value = false;
  detailLoading.value = false;
  if (!row) return;
  const request = new AbortController();
  onCleanup(() => request.abort());
  detailLoading.value = true;
  try {
    const chunk =
      cached?.locale === locale && cached.chunk === row[3]
        ? cached.data
        : await loadChunk(locale, row[3], request.signal);
    if (request.signal.aborted) return;
    candidates.value = readCandidates(chunk, row);
    cached = { locale, chunk: row[3], data: chunk };
  } catch {
    if (!request.signal.aborted) {
      cached = undefined;
      detailError.value = true;
    }
  } finally {
    if (!request.signal.aborted) detailLoading.value = false;
  }
});

type Order = "source" | "bge" | "bm25";
const preferred = ref<Order>("bge");
const hasRank = (column: 7 | 8) => {
  const rows = candidates.value;
  return (
    rows.length > 0 &&
    rows.every((row) => row[column] !== null && row[column]! <= rows.length) &&
    new Set(rows.map((row) => row[column])).size === rows.length
  );
};
const hasBge = computed(() => hasRank(7));
const hasBm25 = computed(() => hasRank(8));
const order = computed<Order>(() =>
  (preferred.value === "bge" && !hasBge.value) ||
  (preferred.value === "bm25" && !hasBm25.value)
    ? "source"
    : preferred.value,
);
const ordered = computed(() => {
  if (order.value === "source") return candidates.value;
  const column = order.value === "bge" ? 7 : 8;
  return [...candidates.value].sort((a, b) => a[column]! - b[column]!);
});
const labels: Record<Label, string> = {
  E: "完全匹配",
  S: "可替代",
  C: "互补",
  I: "无关",
};
const format = (value: number) => value.toLocaleString("zh-CN");
const url = (asin: string) =>
  /^[A-Z0-9]{10}$/.test(asin)
    ? "https://" + markets[market.value].host + "/dp/" + asin
    : null;
</script>

<template>
  <div class="test-browser">
    <header class="test-header">
      <div class="header-inner">
        <a href="/" class="brand"
          ><img
            src="/assets/subeach-logo.png"
            width="32"
            height="32"
            alt=""
          />subeach</a
        >
        <a href="/" class="back"><ArrowLeft :size="15" />购物助手</a>
      </div>
    </header>
    <main class="test-body">
      <div class="test-title">
        <div>
          <h1>商品测试集</h1>
          <p>按真实搜索词查看候选商品、人工标注和模型排名。</p>
        </div>
        <a
          href="https://github.com/amazon-science/esci-data"
          target="_blank"
          rel="noopener noreferrer"
          >Amazon ESCI <ArrowUpRight :size="14"
        /></a>
      </div>
      <div role="group" aria-label="选择站点" class="market-tabs">
        <button
          v-for="(info, key) in markets"
          :key="key"
          type="button"
          :aria-pressed="market === key"
          @click="market = key"
        >
          {{ info.title }}
        </button>
      </div>
      <div class="mode-tabs" role="group" aria-label="资料范围">
        <button :aria-pressed="mode === 'queries'" @click="mode = 'queries'">
          测试查询
        </button>
        <button :aria-pressed="mode === 'catalog'" @click="mode = 'catalog'">
          全部商品
        </button>
      </div>
      <FullCatalog
        v-if="mode === 'catalog'"
        :key="market"
        :market="market"
        @example="openExample"
      />
      <template v-else>
        <div v-if="manifest" class="totals">
          <span
            ><b>{{ format(manifest[market].queries) }}</b> 个查询</span
          >
          <span
            ><b>{{ format(manifest[market].products) }}</b> 件商品</span
          >
          <span
            ><b>{{ format(manifest[market].pairs) }}</b> 条人工标注</span
          >
        </div>
        <p v-else-if="manifestError" class="error" role="alert">
          测试集目录加载失败
          <button type="button" @click="refreshManifest">重试</button>
        </p>
        <p v-else role="status">正在加载测试集目录…</p>
        <div v-if="manifest" class="benchmark-line">
          <span>全量 nDCG@10</span>
          <template v-if="benchmarks[market]"
            ><b>BGE {{ benchmarks[market]!.neural.toFixed(4) }}</b
            ><b>BM25 {{ benchmarks[market]!.bm25.toFixed(4) }}</b>
            <a
              href="/esci-tests/data/benchmark.json"
              target="_blank"
              rel="noopener"
              >评测记录 ↗</a
            ></template
          >
          <span v-else-if="benchmarkStatus === 'loading'" role="status"
            >读取中…</span
          >
          <span v-else
            >指标暂未加载 <button @click="refreshBenchmarks">重试</button></span
          >
        </div>
        <div v-if="manifest" class="test-columns">
          <section aria-label="查询目录" class="panel index-panel">
            <label class="test-search"
              ><Search :size="17" /><input
                type="search"
                aria-label="搜索查询或编号"
                placeholder="搜索查询或编号"
                v-model="search"
            /></label>
            <p v-if="indexLoading" role="status" class="notice">
              正在加载查询…
            </p>
            <p v-else-if="indexError" class="error" role="alert">
              查询目录加载失败 <button @click="indexRetry++">重试</button>
            </p>
            <p v-else-if="!filtered.length" class="notice" role="status">
              没有匹配的查询。
            </p>
            <template v-else>
              <div class="query-label">
                查询目录 <span>{{ format(filtered.length) }} 条</span>
              </div>
              <ul class="queries">
                <li v-for="row in visible" :key="row[0]">
                  <button
                    type="button"
                    :aria-current="
                      selected?.[0] === row[0] ? 'true' : undefined
                    "
                    @click="select(row[0])"
                  >
                    <span>{{ row[1] }}</span
                    ><small>#{{ row[0] }} · {{ row[2] }} 件候选商品</small>
                  </button>
                </li>
              </ul>
              <nav aria-label="查询分页" class="pager">
                <button
                  aria-label="上一页"
                  :disabled="page <= 1"
                  @click="page--"
                >
                  <ChevronLeft :size="17" />
                </button>
                <label
                  >第
                  <input
                    type="number"
                    min="1"
                    :max="pages"
                    :value="page"
                    aria-label="跳至查询页码"
                    @change="jump"
                  />
                  / {{ format(pages) }} 页</label
                >
                <button
                  aria-label="下一页"
                  :disabled="page >= pages"
                  @click="page++"
                >
                  <ChevronRight :size="17" />
                </button>
              </nav>
            </template>
          </section>
          <section ref="detailArea" class="panel detail" aria-label="查询详情">
            <template v-if="selected">
              <small
                >{{ markets[market].title }} · 查询 #{{ selected[0] }}</small
              >
              <h2>{{ selected[1] }}</h2>
              <div class="detail-toolbar">
                <span>{{ selected[2] }} 件候选商品</span
                ><label
                  >排序
                  <select
                    aria-label="商品排序方式"
                    :value="order"
                    :disabled="detailLoading || detailError"
                    @change="
                      preferred = ($event.target as HTMLSelectElement)
                        .value as Order
                    "
                  >
                    <option value="source">原始记录顺序</option>
                    <option v-if="hasBge" value="bge">BGE 模型排名</option>
                    <option v-if="hasBm25" value="bm25">BM25 关键词排名</option>
                  </select></label
                >
              </div>
              <p v-if="market !== 'us' && hasBge" class="notice">
                BGE 使用英文商品模型，在此站点进行跨语言测试。
              </p>
              <p v-if="detailLoading" class="notice" role="status">
                正在读取候选商品…
              </p>
              <p v-else-if="detailError" class="error" role="alert">
                候选商品加载失败 <button @click="detailRetry++">重试</button>
              </p>
              <ol
                v-else
                class="candidates"
                :aria-label="order === 'source' ? '原始记录顺序' : '商品排名'"
              >
                <li v-for="(item, i) in ordered" :key="item[0]">
                  <span class="position">{{ i + 1 }}</span>
                  <div class="product">
                    <span :class="['grade', 'grade-' + item[5]]"
                      >{{ item[5] }} · {{ labels[item[5]] }}</span
                    >
                    <h3>{{ item[2] || "商品标题未收录" }}</h3>
                    <dl>
                      <dt>品牌</dt>
                      <dd>{{ item[3] || "未收录" }}</dd>
                      <dt>颜色</dt>
                      <dd>{{ item[4] || "未收录" }}</dd>
                      <dt>ASIN</dt>
                      <dd>
                        <a
                          v-if="url(item[1])"
                          :href="url(item[1])!"
                          target="_blank"
                          rel="noopener noreferrer"
                          >{{ item[1] }} <ArrowUpRight :size="13" /></a
                        ><span v-else>{{ item[1] }}</span>
                      </dd>
                    </dl>
                  </div>
                </li>
              </ol>
            </template>
            <p v-else class="notice">从查询目录中选择一条搜索词。</p>
          </section>
        </div>
      </template>
    </main>
    <FeedbackHost />
  </div>
</template>

<style scoped src="./test-browser.css"></style>
