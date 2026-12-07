<script setup lang="ts">
import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { ImageOff, ExternalLink } from "@lucide/vue";
import { productIllustrations, productPhotos } from "../../api/productImages";

const props = withDefaults(
  defineProps<{ productId: string; title: string; detail?: boolean }>(),
  { detail: false },
);
const failed = ref(new Set<string>());
const photo = computed(() => productPhotos.entries.value?.get(props.productId));
const drawing = computed(() =>
  productIllustrations.entries.value?.get(props.productId),
);
const image = computed(() =>
  [photo.value, drawing.value].find(
    (entry) => entry && !failed.value.has(entry.url),
  ),
);
const isPhoto = computed(() => !!image.value && image.value === photo.value);
const label = computed(() =>
  isPhoto.value
    ? image.value!.sourceLabel
    : image.value?.sourceLabel === "包装"
      ? "包装示意图"
      : "品类示意图",
);
const box = ref<HTMLElement>();
const visible = ref(false);
const element = ref<HTMLImageElement>();
let observer: IntersectionObserver | undefined;

// Lazy-loaded offscreen cards have no download deadline until they are visible.
watch(
  [() => image.value?.url, visible],
  ([url, shown], _, onCleanup) => {
    if (
      !shown ||
      !url ||
      (element.value?.complete && element.value.naturalWidth > 1)
    )
      return;
    const timer = window.setTimeout(() => {
      if (
        image.value?.url === url &&
        !(element.value?.complete && element.value.naturalWidth > 1)
      )
        failed.value.add(url);
    }, 8000);
    onCleanup(() => window.clearTimeout(timer));
  },
  { flush: "post" },
);

function onError(event: Event) {
  const url = (event.currentTarget as HTMLImageElement).getAttribute("src");
  if (url) failed.value.add(url);
}
function onLoad(event: Event) {
  const img = event.currentTarget as HTMLImageElement;
  if (img.naturalWidth <= 1 || img.naturalHeight <= 1) onError(event);
}
onMounted(() => {
  observer = new IntersectionObserver(([entry]) => {
    visible.value = !!entry?.isIntersecting;
  });
  if (box.value) observer.observe(box.value);
  void productPhotos.load();
  void productIllustrations.load();
});
onUnmounted(() => observer?.disconnect());
</script>

<template>
  <span
    ref="box"
    class="product-picture"
    :class="{ 'picture-detail': detail }"
    :data-kind="image ? (isPhoto ? 'photo' : 'illustration') : 'empty'"
  >
    <template v-if="image">
      <img
        ref="element"
        :key="image.url"
        :src="image.url"
        :alt="isPhoto ? title : image.sourceLabel + '示意图'"
        :loading="detail ? 'eager' : 'lazy'"
        referrerpolicy="no-referrer"
        @error="onError"
        @load="onLoad"
      />
      <a
        v-if="detail && isPhoto"
        class="picture-credit"
        :href="image.sourceUrl"
        target="_blank"
        rel="noopener noreferrer"
        :aria-label="'图片来源：' + label"
        >图片来源 · {{ label }} <ExternalLink :size="12" aria-hidden="true"
      /></a>
      <span
        v-else
        class="picture-credit"
        :title="isPhoto ? '图片来源：' + label : undefined"
        >{{ label }}</span
      >
    </template>
    <span v-else class="picture-empty"
      ><ImageOff :size="20" aria-hidden="true" />暂无实物图</span
    >
  </span>
</template>

<style scoped>
.product-picture {
  position: relative;
  display: grid;
  place-items: center;
  overflow: hidden;
  min-width: 0;
  width: 100%;
  height: var(--picture-height, 110px);
  border-radius: 8px;
  background: #f5f7fa;
  isolation: isolate;
}
.product-picture[data-kind="photo"] {
  background: white;
}
.product-picture img {
  display: block;
  width: 100%;
  height: 100%;
  min-height: 0;
  object-fit: contain;
  padding: 4px 6px 19px;
}
.product-picture[data-kind="illustration"] img {
  object-fit: contain;
  padding: 0 0 14px;
}
.picture-credit {
  position: absolute;
  left: 3px;
  bottom: 2px;
  max-width: calc(100% - 6px);
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  color: #536477;
  background: #fffffff0;
  border-radius: 3px;
  padding: 1px 4px;
  font-size: var(--font-caption);
  line-height: 1.3;
  font-weight: 400;
}
a.picture-credit {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  color: var(--info);
}
.picture-empty {
  display: grid;
  justify-items: center;
  gap: 5px;
  color: var(--text-secondary);
  font-size: var(--font-caption);
}
.picture-detail {
  --picture-height: 204px;
}
@media (max-width: 740px) {
  .picture-detail {
    --picture-height: 156px;
  }
}
</style>
