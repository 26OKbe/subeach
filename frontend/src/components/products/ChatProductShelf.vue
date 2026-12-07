<script setup lang="ts">
import { onMounted, onUnmounted, ref } from "vue";
import {
  ArrowUpRight,
  BottleWine,
  Headphones,
  Mouse,
  ChevronRight,
} from "@lucide/vue";
import { api, type Product } from "../../api/client";

defineProps<{ disabled: boolean }>();
defineEmits<{ select: [product: Product]; browse: [] }>();
// These IDs are curated shortcuts into the same catalog as the product browser.
const picks = [
  { id: "us:B003ELYQJI", label: "入耳式耳机", icon: Headphones },
  { id: "us:B094QH5MWN", label: "无线鼠标", icon: Mouse },
  { id: "us:B079T2CM5V", label: "瓶装饮料", icon: BottleWine },
];
const records = ref<Record<string, Product>>({});
const busy = ref(false);
const failed = ref(false);
const controller = new AbortController();
async function load() {
  if (busy.value) return;
  busy.value = true;
  failed.value = false;
  const missing = picks.filter((pick) => !records.value[pick.id]);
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
      <button type="button" class="shelf-browse" @click="$emit('browse')">
        浏览商品库<ChevronRight :size="14" />
      </button>
    </div>
    <div class="shelf-grid">
      <template v-for="pick in picks" :key="pick.id">
        <button
          v-if="records[pick.id]"
          type="button"
          class="shelf-item"
          :disabled="disabled"
          :aria-label="'咨询' + pick.label"
          :title="records[pick.id]!.title"
          @click="$emit('select', records[pick.id]!)"
        >
          <span class="shelf-glyph"
            ><component :is="pick.icon" :size="18" aria-hidden="true"
          /></span>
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
    <small class="shelf-note"
      >Amazon ESCI 历史商品资料 · 价格和库存以商家页面为准</small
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
  grid-template-columns: auto 1fr auto;
}
.shelf-product-title {
  grid-column: 1 / -1;
  grid-row: 2;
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
  grid-row: 1;
  grid-column: 3;
}
.shelf-item:hover,
.shelf-item:focus-visible {
  border-color: var(--blue);
  background: #f4faff;
}
.shelf-glyph {
  display: grid;
  place-items: center;
  color: #28799b;
  background: #e8f4fa;
  border-radius: 7px;
  width: 32px;
  height: 32px;
  flex: none;
}
.shelf-item:nth-child(2) .shelf-glyph {
  color: #6457a4;
  background: #f1eef9;
}
.shelf-item:nth-child(3) .shelf-glyph {
  color: #4e7962;
  background: #edf6ef;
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
@media (max-width: 740px) {
  .shelf-grid {
    grid-template-columns: 1fr;
    gap: 5px;
  }
  .shelf-item {
    padding: 6px 10px;
  }
  .shelf-product-title {
    white-space: nowrap;
    display: block;
    text-overflow: ellipsis;
    margin-left: 35px;
  }
  .shelf-copy {
    display: flex;
    align-items: center;
    gap: 10px;
  }
  .shelf-glyph {
    width: 26px;
    height: 26px;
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
