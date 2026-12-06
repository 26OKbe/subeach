<script setup lang="ts">
import {
  BookOpen,
  FlaskConical,
  Info,
  MessageCircle,
  ListTodo,
  Columns2,
  Box,
} from "@lucide/vue";
import type { Page } from "../../types/chat";
defineProps<{ page: Page; unreadCount: number; taskAttention: number }>();
defineEmits<{ navigate: [page: Page]; about: [] }>();
</script>
<template>
  <nav class="navigation-rail" aria-label="主导航">
    <button
      class="personal-avatar"
      aria-label="关于 subeach"
      @click="$emit('about')"
    >
      <img src="/assets/subeach-logo.png" alt="" />
    </button>
    <div class="rail-buttons">
      <button
        :class="{ selected: page === 'chat' }"
        aria-label="客服会话"
        title="消息"
        @click="$emit('navigate', 'chat')"
      >
        <MessageCircle :size="24" /><span
          v-if="unreadCount"
          class="notification-dot"
          aria-label="有未读回复"
        ></span></button
      ><button
        :class="{ selected: page === 'products' }"
        aria-label="商品资料"
        title="真实商品资料"
        @click="$emit('navigate', 'products')"
      >
        <Box :size="22" /></button
      ><button
        :class="{ selected: page === 'tasks' }"
        aria-label="待办事项"
        title="待办事项"
        @click="$emit('navigate', 'tasks')"
      >
        <ListTodo :size="22" /><span
          v-if="taskAttention"
          class="notification-badge"
          aria-hidden="true"
          >{{ taskAttention > 99 ? "99+" : taskAttention }}</span
        ><span v-if="taskAttention" class="sr-only"
          >有 {{ taskAttention }} 项待办提醒</span
        ></button
      ><button
        :class="{ selected: page === 'compare' }"
        aria-label="模型对照"
        title="模型对照"
        @click="$emit('navigate', 'compare')"
      >
        <Columns2 :size="22" /></button
      ><button
        :class="{ selected: page === 'knowledge' }"
        aria-label="知识库"
        title="购物帮助"
        @click="$emit('navigate', 'knowledge')"
      >
        <BookOpen :size="22" /></button
      ><button
        :class="{ selected: page === 'experiments' }"
        aria-label="实验中心"
        title="实验中心"
        @click="$emit('navigate', 'experiments')"
      >
        <FlaskConical :size="22" />
      </button>
    </div>
    <button
      class="rail-about"
      aria-label="关于应用"
      title="关于 subeach"
      @click="$emit('about')"
    >
      <Info :size="22" />
    </button>
  </nav>
</template>
