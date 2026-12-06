<script setup lang="ts">
defineProps<{ label: string; detail?: string }>();
</script>
<template>
  <div class="progress-notice" role="status" aria-live="polite">
    <div class="progress-notice-copy">
      <span>{{ label }}</span
      ><small v-if="detail">{{ detail }}</small>
    </div>
    <div
      class="indeterminate-progress"
      role="progressbar"
      :aria-label="label"
      aria-valuetext="处理中"
    >
      <span />
    </div>
  </div>
</template>
