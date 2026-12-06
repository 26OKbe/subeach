<script setup lang="ts">
import { Plus, Search, Truck, Ticket } from "@lucide/vue";
import AsyncButton from "../feedback/AsyncButton.vue";
defineProps<{
  preview: boolean;
  activeTitle: string;
  loading: boolean;
  resetting: boolean;
  search: string;
  unreadCount: number;
}>();
defineEmits<{ new: []; select: []; search: [value: string] }>();
</script>
<template>
  <aside class="conversation-sidebar">
    <header class="sidebar-heading">
      <strong>subeach</strong><span>购物助手</span>
    </header>
    <div class="conversation-search">
      <label
        ><Search :size="16" /><input
          :value="search"
          placeholder="搜索"
          aria-label="搜索知识条目"
          @input="
            $emit('search', ($event.target as HTMLInputElement).value)
          " /></label
      ><AsyncButton
        aria-label="新建咨询"
        title="新建咨询"
        :disabled="loading"
        :busy="resetting"
        @click="$emit('new')"
      >
        <Plus :size="21" />
      </AsyncButton>
    </div>
    <div class="conversation-tabs">
      <span class="active">消息</span
      ><span>{{ preview ? "示例会话" : "当前会话" }}</span>
    </div>
    <div class="conversation-list">
      <button class="conversation-item active" @click="$emit('select')">
        <span class="contact-avatar brand-avatar"
          ><img src="/assets/subeach-logo.png" alt="" /></span
        ><span class="conversation-copy"
          ><strong>购物客服</strong><small>{{ activeTitle }}</small></span
        ><span class="conversation-meta"
          ><span>{{ preview ? "示例" : "现在" }}</span
          ><i
            v-if="unreadCount"
            class="notification-dot"
            aria-label="有未读回复"
          ></i
        ></span></button
      ><template v-if="preview"
        ><div class="conversation-item sample">
          <span class="contact-avatar mint"><Truck :size="24" /></span
          ><span class="conversation-copy"
            ><strong>物流与配送</strong><small>如何查询包裹进度？</small></span
          ><span class="conversation-meta">示例</span>
        </div>
        <div class="conversation-item sample">
          <span class="contact-avatar apricot"><Ticket :size="24" /></span
          ><span class="conversation-copy"
            ><strong>优惠与支付</strong
            ><small>查看优惠券的适用条件</small></span
          ><span class="conversation-meta">示例</span>
        </div></template
      >
    </div>
  </aside>
</template>
