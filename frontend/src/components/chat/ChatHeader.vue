<script setup lang="ts">
import { Bell, LoaderCircle, PanelRight, RefreshCw } from "@lucide/vue";
import AsyncButton from "../feedback/AsyncButton.vue";
import type { Page } from "../../types/chat";
import type { ModelInfo } from "../../api/client";
defineProps<{
  page: Page;
  connection: string;
  preview: boolean;
  detailsOpen: boolean;
  taskAttention: number;
  models: ModelInfo[];
  selectedModelId: string;
  loading: boolean;
  modelsLoading: boolean;
  modelsError: string;
  switching: boolean;
  pendingModelId: string;
}>();
defineEmits<{
  details: [];
  tasks: [];
  model: [id: string];
  refreshModels: [];
}>();
</script>
<template>
  <header class="chat-titlebar">
    <div class="chat-title">
      <span class="contact-avatar brand-avatar small"
        ><img src="/assets/subeach-logo.png" alt="" /></span
      ><span
        ><strong>{{
          page === "chat"
            ? "购物客服"
            : page === "knowledge"
              ? "购物帮助"
              : page === "tasks"
                ? "待办事项"
                : page === "compare"
                  ? "模型对照"
                  : page === "products"
                    ? "商品资料"
                    : "实验中心"
        }}</strong
        ><small
          ><i :class="{ offline: connection === '连接失败' }"></i
          >{{ preview ? "界面预览 · 示例对话" : connection }}</small
        ></span
      >
    </div>
    <div class="titlebar-actions">
      <label v-if="page === 'chat' && !preview" class="model-selector"
        ><span class="sr-only">回答模型</span
        ><select
          aria-label="回答模型"
          :value="selectedModelId"
          :disabled="loading || modelsLoading || !models.length"
          :aria-busy="switching || modelsLoading || undefined"
          @change="$emit('model', ($event.target as HTMLSelectElement).value)"
        >
          <option v-if="!models.length" value="bm25">
            {{
              modelsLoading
                ? "模型加载中"
                : modelsError
                  ? "模型加载失败"
                  : "暂无可用模型"
            }}
          </option>
          <option
            v-for="model in models"
            :key="model.id"
            :value="model.id"
            :disabled="model.status !== 'ready'"
          >
            {{ model.label }}{{ model.status !== "ready" ? " · 未就绪" : "" }}
          </option></select
        ><LoaderCircle
          v-if="switching"
          :size="15"
          class="feedback-spin"
          aria-label="正在切换模型"
        /><span v-if="switching" class="sr-only"
          >正在切换至
          {{ models.find((model) => model.id === pendingModelId)?.label }}</span
        ></label
      >
      <AsyncButton
        v-if="page === 'chat' && !preview"
        aria-label="刷新回答模型"
        title="刷新回答模型"
        :busy="modelsLoading"
        :disabled="loading"
        @click="$emit('refreshModels')"
        ><RefreshCw :size="17"
      /></AsyncButton>
      <span class="demo-label">演示</span
      ><button
        class="reminder-button"
        aria-label="提醒与待办"
        title="提醒与待办"
        @click="$emit('tasks')"
      >
        <Bell :size="20" /><span
          v-if="taskAttention"
          class="notification-dot"
          aria-label="有待处理提醒"
        ></span></button
      ><button
        aria-label="咨询资料"
        :aria-expanded="detailsOpen"
        title="咨询资料"
        @click="$emit('details')"
      >
        <PanelRight :size="20" />
      </button>
    </div>
  </header>
</template>
