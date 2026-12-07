<script setup lang="ts">
import {
  computed,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from "vue";
import { ArrowUpRight, ChevronLeft, ChevronRight, Search } from "@lucide/vue";
import {
  markets,
  loadCatalogIndex,
  loadCatalogPage,
} from "../../api/esciTests";
import type { Market, CatalogIndex, CatalogRow } from "../../api/esciTests";
const props = defineProps<{ market: Market }>();
const emit = defineEmits<{ example: [id: number] }>();
const index = shallowRef<CatalogIndex>();
const indexError = ref(false);
const pageError = ref(false);
const loading = ref(false);
const searching = ref(false);
const page = ref(1);
const size = 20;
const pages = computed(() =>
  Math.max(1, Math.ceil((index.value?.total ?? 0) / size)),
);
const rows = shallowRef<CatalogRow[]>([]);
const input = ref("");
const target = ref("");
const searchMessage = ref("");
const searchError = ref(false);
const retryPage = ref(0);
const cache = new Map<number, CatalogRow[]>();
let indexRequest: AbortController | undefined;
let searchRequest: AbortController | undefined;
async function init() {
  indexRequest?.abort();
  const request = (indexRequest = new AbortController());
  indexError.value = false;
  try {
    const result = await loadCatalogIndex(props.market, request.signal);
    if (!request.signal.aborted) index.value = result;
  } catch {
    if (!request.signal.aborted) indexError.value = true;
  }
}
onMounted(init);
onBeforeUnmount(() => {
  indexRequest?.abort();
  searchRequest?.abort();
});
async function block(n: number, data: CatalogIndex, signal: AbortSignal) {
  const cached = cache.get(n);
  if (cached) return cached;
  const fetched = await loadCatalogPage(props.market, n, data, signal);
  if (!signal.aborted) {
    const oldest = cache.keys().next().value;
    if (cache.size >= 4 && oldest !== undefined) cache.delete(oldest);
    cache.set(n, fetched);
  }
  return fetched;
}
watch([page, index, retryPage], async ([num, info], _, onCleanup) => {
  rows.value = [];
  pageError.value = false;
  if (!info) return;
  const request = new AbortController();
  onCleanup(() => request.abort());
  loading.value = true;
  try {
    const first = (num - 1) * size;
    const end = Math.min(first + size, info.total);
    const result: CatalogRow[] = [];
    for (let i = 0; i < info.offsets.length; i++) {
      const start = info.offsets[i]!;
      if (start >= end) break;
      if (start + info.pages[i]![2] <= first) continue;
      const data = await block(i, info, request.signal);
      if (request.signal.aborted) return;
      result.push(...data.slice(Math.max(0, first - start), end - start));
    }
    if (!request.signal.aborted) rows.value = result;
  } catch {
    if (!request.signal.aborted) pageError.value = true;
  } finally {
    if (!request.signal.aborted) loading.value = false;
  }
});
function setPage(num: number) {
  searchRequest?.abort();
  searching.value = false;
  searchMessage.value = "";
  target.value = "";
  if (Number.isFinite(num))
    page.value = Math.min(pages.value, Math.max(1, Math.trunc(num)));
}
function jump(event: Event) {
  const field = event.target as HTMLInputElement;
  setPage(field.valueAsNumber);
  field.value = String(page.value);
}
async function lookup() {
  if (!index.value) return;
  const code = input.value.trim().toUpperCase();
  searchRequest?.abort();
  const request = (searchRequest = new AbortController());
  searching.value = false;
  searchMessage.value = "";
  searchError.value = false;
  target.value = "";
  if (!/^[A-Z0-9]{10}$/.test(code)) {
    searchMessage.value = "请输入完整的 10 位 ASIN。";
    return;
  }
  const info = index.value;
  const n = info.pages.findIndex(
    ([first, last]) => code >= first && code <= last,
  );
  searching.value = true;
  try {
    const data = n < 0 ? [] : await block(n, info, request.signal);
    if (request.signal.aborted) return;
    const row = data.findIndex((item) => item[0] === code);
    if (row < 0) {
      searchMessage.value = "此站点没有该 ASIN。";
      return;
    }
    page.value = Math.floor((info.offsets[n]! + row) / size) + 1;
    target.value = code;
    searchMessage.value = "已定位 " + code;
  } catch {
    if (!request.signal.aborted) {
      searchMessage.value = "查询失败，请重试。";
      searchError.value = true;
    }
  } finally {
    if (!request.signal.aborted) searching.value = false;
  }
}
</script>
<template>
  <section class="catalog" aria-label="全量商品目录">
    <div class="catalog-heading">
      <h2>{{ markets[market].title }}商品目录</h2>
      <span v-if="index">{{ index.total.toLocaleString("zh-CN") }} 件商品</span>
    </div>
    <form class="lookup" @submit.prevent="lookup">
      <label
        ><Search :size="16" /><input
          aria-label="精确 ASIN"
          v-model="input"
          type="search"
          maxlength="24"
          placeholder="输入完整 ASIN，如 B00004T7X2" /></label
      ><button type="submit" :disabled="!index || searching">
        {{ searching ? "查找中…" : "查找 ASIN" }}
      </button>
    </form>
    <p v-if="searchMessage" class="message" role="status">
      {{ searchMessage }}
      <button v-if="searchError" @click="lookup">重试</button>
    </p>
    <p v-if="indexError" role="alert" class="message">
      商品索引加载失败 <button @click="init">重试</button>
    </p>
    <p v-else-if="!index" class="message" role="status">正在加载商品索引…</p>
    <template v-else>
      <nav aria-label="商品分页">
        <span>每页 {{ size }} 件</span
        ><button
          aria-label="上一页商品"
          :disabled="page <= 1"
          @click="setPage(page - 1)"
        >
          <ChevronLeft :size="16" />
        </button>
        <label
          >第
          <input
            type="number"
            min="1"
            :max="pages"
            :value="page"
            @change="jump"
            aria-label="商品页码"
          />
          / {{ pages.toLocaleString("zh-CN") }} 页</label
        >
        <button
          aria-label="下一页商品"
          :disabled="page >= pages"
          @click="setPage(page + 1)"
        >
          <ChevronRight :size="16" />
        </button>
      </nav>
      <p v-if="loading" role="status" class="message">正在读取商品…</p>
      <p v-else-if="pageError" class="message" role="alert">
        商品列表加载失败 <button @click="retryPage++">重试</button>
      </p>
      <ul v-else>
        <li
          v-for="item in rows"
          :key="item[0]"
          :class="{ target: item[0] === target }"
        >
          <h3>{{ item[1] || "商品标题未收录" }}</h3>
          <div class="ids">
            <span>品牌 · {{ item[2] || "未收录" }}</span
            ><span>颜色 · {{ item[3] || "未收录" }}</span
            ><a
              v-if="/^[A-Z0-9]{10}$/.test(item[0])"
              :href="'https://' + markets[market].host + '/dp/' + item[0]"
              target="_blank"
              rel="noopener noreferrer"
              >{{ item[0] }} <ArrowUpRight :size="12" /></a
            ><span v-else>{{ item[0] }}</span>
          </div>
          <div class="sample">
            <span>{{
              item[4] ? "官方测试标注 " + item[4] + " 条" : "暂无官方测试标注"
            }}</span
            ><button v-if="item[5] !== null" @click="emit('example', item[5])">
              看样例查询 →
            </button>
          </div>
        </li>
      </ul>
    </template>
  </section>
</template>
<style scoped>
.catalog {
  border: 1px solid var(--border);
  border-radius: 12px;
  background: white;
  padding: 20px;
}
.catalog-heading,
.lookup,
.lookup label,
nav,
.ids,
.sample,
.ids a {
  display: flex;
  align-items: center;
  gap: 8px;
}
h2,
h3,
p,
ul {
  margin: 0;
}
h2 {
  font-size: var(--font-title);
}
h3 {
  font-size: var(--font-body);
  overflow-wrap: anywhere;
}
h2,
h3 {
  font-weight: var(--weight-semibold);
}
.catalog-heading {
  margin-bottom: 12px;
  justify-content: space-between;
}
.catalog-heading span,
nav,
.ids,
.sample {
  color: var(--text-secondary);
  font-size: var(--font-caption);
}
.lookup label {
  background: var(--chat-bg);
  border-radius: 6px;
  padding: 7px 9px;
  flex: 1;
  max-width: 400px;
  min-width: 0;
}
.lookup input {
  border: 0;
  background: transparent;
  min-width: 0;
  width: 100%;
}
.lookup button,
nav button {
  padding: 7px 10px;
  background: var(--info-bg);
  color: var(--info);
  border-radius: 6px;
}
nav {
  justify-content: flex-end;
  margin: 10px 0;
  flex-wrap: wrap;
}
nav span {
  margin-right: auto;
}
nav input {
  width: 72px;
  font: inherit;
  padding: 4px;
  border-radius: 4px;
  border: 1px solid var(--border);
}
ul {
  padding: 0;
  list-style: none;
}
li {
  border-top: 1px solid var(--border);
  padding: 11px 6px;
}
li.target {
  background: var(--info-bg);
  border-left: 3px solid var(--info);
  padding-left: 10px;
}
.ids,
.sample {
  flex-wrap: wrap;
  margin-top: 5px;
  overflow-wrap: anywhere;
}
.ids {
  gap: 4px 14px;
}
.sample button,
.message button,
.ids a {
  color: var(--info);
  padding: 0;
}
.message {
  padding: 10px 0;
  color: var(--text-secondary);
}
@media (max-width: 760px) {
  .catalog {
    padding: 13px;
  }
  .lookup button {
    flex-shrink: 0;
  }
}
</style>
