<script setup lang="ts">
import { BookOpen, ChevronRight, X } from "@lucide/vue";
defineEmits<{ close: []; suggest: [text: string] }>();
</script>
<template>
  <aside class="conversation-details">
    <header>
      <strong>咨询资料</strong
      ><button aria-label="收起咨询资料" @click="$emit('close')">
        <X :size="18" />
      </button>
    </header>
    <div class="detail-section">
      <h3>购物帮助</h3>
      <button @click="$emit('suggest', '我的退款什么时候到账')">
        <BookOpen :size="16" />退款进度与到账<ChevronRight :size="14" /></button
      ><button @click="$emit('suggest', '退货运费由谁承担')">
        <BookOpen :size="16" />退货运费说明<ChevronRight :size="14" /></button
      ><button @click="$emit('suggest', '快递物流进度在哪里查看')">
        <BookOpen :size="16" />物流查询指南<ChevronRight :size="14" />
      </button>
    </div>
    <div class="detail-section">
      <h3>咨询信息</h3>
      <dl>
        <dt>知识来源</dt>
        <dd>演示商店</dd>
        <dt>服务范围</dt>
        <dd>购物常见问题</dd>
      </dl>
      <p>点击答案来源，查看完整说明。</p>
    </div>
    <div class="detail-art">
      <img src="/assets/subeach-coast.png" alt="" /><span
        >有问题，聊一聊。</span
      >
    </div>
  </aside>
</template>
