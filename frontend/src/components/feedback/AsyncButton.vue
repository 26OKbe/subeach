<script setup lang="ts">
import { LoaderCircle } from "@lucide/vue";
withDefaults(
  defineProps<{
    busy?: boolean;
    busyLabel?: string;
    disabled?: boolean;
    type?: "button" | "submit" | "reset";
  }>(),
  { busy: false, disabled: false, type: "button" },
);
</script>
<template>
  <button
    :type="type"
    :disabled="busy || disabled"
    :aria-busy="busy || undefined"
    class="async-button"
  >
    <LoaderCircle
      v-if="busy"
      :size="16"
      class="feedback-spin"
      aria-hidden="true"
    />
    <template v-if="busy && busyLabel">{{ busyLabel }}</template>
    <slot v-else />
  </button>
</template>
