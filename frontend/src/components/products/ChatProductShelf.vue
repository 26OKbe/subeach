<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref } from "vue";
import { ArrowUpRight, ChevronRight } from "@lucide/vue";
import { api, type Product } from "../../api/client";
import ProductPicture from "./ProductPicture.vue";
import { useProductCategories } from "../../composables/useProductCategories";

defineProps<{ disabled: boolean }>();
const emit = defineEmits<{
  select: [product: Product];
  browse: [category?: string];
}>();
const { categories, categoriesFailed, loadCategories } = useProductCategories();
function chooseMore(event: Event) {
  const select = event.target as HTMLSelectElement;
  if (select.value) emit("browse", select.value);
}
// These IDs are curated shortcuts into the same catalog as the product browser.
const picks = [
  { id: "us:B003ELYQJI", label: "入耳式耳机" },
  { id: "us:B094QH5MWN", label: "无线鼠标" },
  { id: "us:B079T2CM5V", label: "瓶装饮料" },
];
const groups = computed(() => {
  const otherPicks = categories.value.flatMap((category) =>
    category.featuredId &&
    !picks.some((pick) => pick.id === category.featuredId)
      ? [{ id: category.featuredId, label: category.label }]
      : [],
  );
  const rows = [picks];
  for (let i = 0; i < otherPicks.length; i += 3)
    rows.push(otherPicks.slice(i, i + 3));
  return rows;
});
const groupIndex = ref(0);
const visiblePicks = computed(() => groups.value[groupIndex.value] ?? picks);
function nextGroup() {
  if (busy.value) return;
  groupIndex.value = (groupIndex.value + 1) % groups.value.length;
  void load();
}
const records = ref<Record<string, Product>>({});
const busy = ref(false);
const failed = ref(false);
const controller = new AbortController();
async function load() {
  if (busy.value) return;
  busy.value = true;
  failed.value = false;
  const missing = visiblePicks.value.filter((pick) => !records.value[pick.id]);
  await Promise.all(
    missing.map(async (pick) => {
      try {
        const item = await api.product(pick.id, controller.signal);
        if (!controller.signal.aborted) records.value[pick.id] = item;
      } catch {
        if (!controller.signal.aborted) failed.value = true;
      }
    }),
  );
  if (!controller.signal.aborted) busy.value = false;
}
onMounted(load);
onUnmounted(() => controller.abort());
</script>
<template>
  <section class="chat-shelf" aria-label="挑选商品咨询" :aria-busy="busy">
    <div class="shelf-heading">
      <h2>选一件商品来问</h2>
      <button
        v-if="groups.length > 1"
        type="button"
        class="shelf-cycle"
        :disabled="busy || disabled"
        aria-label="换一组推荐商品"
        @click="nextGroup"
      >
        换一组
      </button>
      <button type="button" class="shelf-browse" @click="$emit('browse')">
        浏览商品库<ChevronRight :size="14" />
      </button>
    </div>
    <div class="shelf-grid">
      <template v-for="pick in visiblePicks" :key="pick.id">
        <button
          v-if="records[pick.id]"
          type="button"
          class="shelf-item"
          :disabled="disabled"
          :aria-label="'咨询' + pick.label"
          :title="records[pick.id]!.title"
          @click="$emit('select', records[pick.id]!)"
        >
          <ProductPicture
            class="shelf-picture"
            :product-id="pick.id"
            :title="records[pick.id]!.title"
          />
          <span class="shelf-copy"
            ><strong>{{ pick.label }}</strong
            ><small>{{ records[pick.id]!.brand }}</small></span
          >
          <span class="shelf-product-title">{{ records[pick.id]!.title }}</span>
          <ArrowUpRight class="shelf-open" :size="13" aria-hidden="true" />
        </button>
      </template>
    </div>
    <div v-if="busy" role="status" class="shelf-status">正在读取商品资料…</div>
    <div v-if="failed && !busy" role="alert" class="shelf-status">
      部分商品资料未加载 <button class="text-button" @click="load">重试</button>
    </div>
    <div
      v-if="categories.length"
      class="shelf-categories"
      aria-label="按品类找商品"
      role="group"
    >
      <button
        v-for="category in categories.slice(0, 4)"
        :key="category.id"
        type="button"
        :disabled="disabled"
        @click="emit('browse', category.id)"
      >
        {{ category.label }}
      </button>
      <select
        v-if="categories.length > 4"
        aria-label="浏览更多品类"
        :disabled="disabled"
        @change="chooseMore"
      >
        <option value="">更多品类</option>
        <option
          v-for="category in categories.slice(4)"
          :key="category.id"
          :value="category.id"
        >
          {{ category.label }}
        </option>
      </select>
    </div>
    <div v-else-if="categoriesFailed" class="shelf-status" role="status">
      品类暂未加载
      <button type="button" class="text-button" @click="loadCategories">
        重试品类
      </button>
    </div>
    <small class="shelf-note"
      >Amazon ESCI 历史商品资料 ·
      <a href="/esci-tests/">浏览完整数据集</a></small
    >
  </section>
</template>
<style scoped>
.chat-shelf {
  width: min(100%, 610px);
  margin: 10px 0 18px;
  text-align: left;
}
.shelf-heading,
.shelf-item,
.shelf-browse {
  display: flex;
  align-items: center;
}
.shelf-heading {
  justify-content: space-between;
  gap: 8px;
  margin: 0 0 10px;
}
.shelf-heading h2 {
  font-size: var(--font-title);
  font-weight: 600;
  margin: 0;
}
.shelf-cycle {
  margin-left: auto;
  color: var(--info);
  font-size: var(--font-caption);
  padding: 5px 8px;
}
.shelf-browse {
  color: var(--info);
  font-size: var(--font-caption);
  padding: 5px;
  gap: 3px;
}
.shelf-grid {
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
  gap: 8px;
}
.shelf-item {
  min-width: 0;
  position: relative;
  gap: 9px;
  text-align: left;
  background: white;
  border: 1px solid #dbe3ec;
  border-radius: 9px;
  padding: 13px 10px;
}
.shelf-item {
  display: grid;
  grid-template-columns: minmax(0, 1fr) auto;
}
.shelf-picture {
  grid-column: 1 / -1;
  grid-row: 1;
  --picture-height: 98px;
}
.shelf-product-title {
  grid-column: 1 / -1;
  grid-row: 3;
  font-size: var(--font-caption);
  color: var(--text-secondary);
  line-height: 1.55;
  overflow: hidden;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow-wrap: anywhere;
}
.shelf-open {
  grid-row: 2;
  grid-column: 2;
}
.shelf-item:hover,
.shelf-item:focus-visible {
  border-color: var(--blue);
  background: #f4faff;
}
.shelf-copy {
  display: grid;
  min-width: 0;
  gap: 3px;
}
.shelf-copy strong {
  font-size: var(--font-body);
  font-weight: 600;
}
.shelf-copy small,
.shelf-status,
.shelf-note {
  font-size: var(--font-caption);
  color: var(--text-secondary);
}
.shelf-copy small {
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}
.shelf-open {
  color: var(--text-muted);
  margin-left: auto;
  flex: none;
}
.shelf-note {
  display: block;
  margin-top: 9px;
}
.shelf-categories {
  display: flex;
  flex-wrap: wrap;
  gap: 5px;
  margin-top: 9px;
}
.shelf-categories button,
.shelf-categories select {
  background: white;
  border: 1px solid #dbe3ec;
  color: var(--text-secondary);
  border-radius: 6px;
  padding: 4px 7px;
  font-size: var(--font-caption);
  cursor: pointer;
}
.shelf-categories button:hover,
.shelf-categories select:hover {
  color: var(--info);
  border-color: #9fcae9;
}
@media (max-width: 740px) {
  .shelf-grid {
    grid-template-columns: 1fr;
    gap: 5px;
  }
  .shelf-item {
    padding: 6px 10px;
    grid-template-columns: 86px minmax(0, 1fr) auto;
    gap: 3px 9px;
  }
  .shelf-picture {
    grid-column: 1;
    grid-row: 1 / span 2;
    --picture-height: 56px;
  }
  .shelf-open {
    grid-column: 3;
    grid-row: 1 / span 2;
  }
  .shelf-product-title {
    white-space: nowrap;
    display: block;
    text-overflow: ellipsis;
    grid-column: 2;
    grid-row: 2;
    align-self: start;
  }
  .shelf-copy {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .shelf-note {
    line-height: 1.6;
  }
  .chat-shelf {
    max-width: 390px;
    margin: 8px 0 12px;
  }
}
</style>
