<script setup lang="ts">
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import { BookOpen, ChevronRight, RefreshCw, X } from "@lucide/vue";
import NavigationRail from "./components/layout/NavigationRail.vue";
import ConversationList from "./components/conversation/ConversationList.vue";
import ChatHeader from "./components/chat/ChatHeader.vue";
import MessageList from "./components/chat/MessageList.vue";
import MessageInput from "./components/chat/MessageInput.vue";
import ConversationDetails from "./components/chat/ConversationDetails.vue";
import SourceDialog from "./components/knowledge/SourceDialog.vue";
import TaskBoard from "./components/tasks/TaskBoard.vue";
import ModelComparison from "./components/models/ModelComparison.vue";
import ExperimentPanel from "./components/models/ExperimentPanel.vue";
import ChatProductShelf from "./components/products/ChatProductShelf.vue";
import ChatProductContext from "./components/products/ChatProductContext.vue";
import ProductDetailDialog from "./components/products/ProductDetailDialog.vue";
import ProductBrowser from "./components/products/ProductBrowser.vue";
import AsyncButton from "./components/feedback/AsyncButton.vue";
import ProgressNotice from "./components/feedback/ProgressNotice.vue";
import FeedbackHost from "./components/feedback/FeedbackHost.vue";
import { useFaqChat } from "./composables/useFaqChat";
import { useTodos } from "./composables/useTodos";
import type { Source } from "./api/client";
import type { Message } from "./types/chat";
const chat = useFaqChat();
const todos = useTodos(chat.preview);
const addedTodoIds = computed(() =>
  todos.items.value
    .map((item) => item.sourceMessageId)
    .filter((id): id is string => !!id),
);
const {
  items: todoItems,
  attentionCount: taskAttention,
  overdueCount,
  error: todoError,
  feedback: todoFeedback,
} = todos;
watch(chat.page, (page) => {
  if (page === "tasks") todos.markSeen();
});
function addAnswerTodo(message: Message) {
  todos.add({
    title: `跟进：${message.response?.sources[0]?.title ?? "客服咨询"}`,
    priority: "normal",
    dueDate: "",
    sourceMessageId: message.id,
  });
}
const detailsOpen = ref(false);
const aboutOpen = ref(false);
const aboutPanel = ref<HTMLElement>();
let aboutPreviousFocus: HTMLElement | null = null;
watch(aboutOpen, async (open) => {
  if (open) {
    aboutPreviousFocus = document.activeElement as HTMLElement | null;
    await nextTick();
    aboutPanel.value?.querySelector<HTMLButtonElement>("button")?.focus();
    window.addEventListener("keydown", aboutKeydown);
  } else {
    window.removeEventListener("keydown", aboutKeydown);
    if (aboutPreviousFocus?.isConnected) aboutPreviousFocus.focus();
  }
});
function aboutKeydown(event: KeyboardEvent) {
  if (event.key === "Escape") aboutOpen.value = false;
  if (event.key === "Tab") {
    const controls =
      aboutPanel.value?.querySelectorAll<HTMLElement>("button, a[href]");
    const first = controls?.[0];
    const last = controls?.[controls.length - 1];
    if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last?.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first?.focus();
    }
  }
}
onUnmounted(() => window.removeEventListener("keydown", aboutKeydown));
const selectedSource = ref<Source>();
const productDetailId = ref<string>();
const browseCategory = ref("");
function browseProducts(category = "") {
  browseCategory.value = category;
  chat.navigate("products");
}
watch(chat.page, (current) => {
  if (current !== "products") browseCategory.value = "";
});
function openSource(source: Source) {
  if (source.sourceType === "product") productDetailId.value = source.faqId;
  else selectedSource.value = source;
}
const {
  preview,
  page,
  messages,
  draft,
  loading,
  error,
  search,
  knowledge,
  connection,
  activeTitle,
  models,
  selectedModelId,
  experiments,
  experimentLoading,
  latency,
  experimentCollections,
  selectedCollection,
} = chat;
</script>
<template>
  <div class="desktop-client">
    <NavigationRail
      :page="page"
      :unread-count="chat.unreadCount.value"
      :task-attention="taskAttention"
      @navigate="chat.navigate"
      @about="aboutOpen = true"
    />
    <ConversationList
      :preview="preview"
      :active-title="activeTitle"
      :loading="loading"
      :resetting="chat.operation.value === 'reset'"
      :search="search"
      :unread-count="chat.unreadCount.value"
      @new="chat.reset"
      @select="page = 'chat'"
      @search="chat.findKnowledge"
    />
    <main class="chat-workspace">
      <ChatHeader
        :page="page"
        :connection="connection"
        :preview="preview"
        :details-open="detailsOpen"
        :task-attention="taskAttention"
        :models="models"
        :selected-model-id="selectedModelId"
        :loading="loading"
        :models-loading="chat.modelsLoading.value"
        :models-error="chat.modelsError.value"
        :switching="chat.operation.value === 'switch-model'"
        :pending-model-id="chat.pendingModelId.value"
        @details="detailsOpen = !detailsOpen"
        @tasks="chat.navigate('tasks')"
        @model="chat.selectModel"
        @refresh-models="chat.refreshModels()"
      />
      <ProgressNotice
        v-if="loading && !chat.sending.value"
        :label="chat.operationLabel.value"
        detail="完成后会自动更新，当前内容会保留到操作成功。"
      />
      <div v-if="error" class="error-notice" role="alert">
        <span>{{ error }}</span
        ><button aria-label="关闭提示" @click="error = ''">
          <X :size="16" />
        </button>
      </div>
      <template v-if="page === 'chat'">
        <div
          v-if="chat.modelsError.value || chat.knowledgeError.value"
          class="service-recovery inline-notice danger"
          role="alert"
        >
          <span>{{ chat.modelsError.value || chat.knowledgeError.value }}</span>
          <AsyncButton
            :busy="chat.modelsLoading.value || chat.knowledgeLoading.value"
            busy-label="正在连接"
            class="text-button"
            @click="chat.reconnect"
            >重新连接</AsyncButton
          >
        </div>
        <MessageList
          :messages="messages"
          :loading="chat.sending.value"
          :busy="loading"
          :todo-message-ids="addedTodoIds"
          :preview="preview"
          @source="openSource"
          @choose="chat.choose"
          @suggest="chat.suggest"
          @todo="addAnswerTodo"
          @retry="chat.retryMessage"
        >
          <template #products
            ><ChatProductShelf
              v-if="!preview"
              :disabled="loading"
              @select="chat.selectProduct"
              @browse="browseProducts"
          /></template>
        </MessageList>
        <div v-if="todoFeedback" class="todo-feedback" role="status">
          <span>{{ todoFeedback }}</span
          ><button
            @click="
              chat.navigate('tasks');
              todoFeedback = '';
            "
          >
            查看待办</button
          ><button aria-label="关闭待办提示" @click="todoFeedback = ''">
            <X :size="15" />
          </button>
        </div>
        <ChatProductContext
          v-if="chat.selectedProduct.value"
          :product="chat.selectedProduct.value"
          :busy="loading"
          :can-send="chat.canSend.value"
          @ask="chat.askProduct"
          @clear="chat.selectProduct()"
          @details="productDetailId = chat.selectedProduct.value?.id"
        />
        <MessageInput
          v-model="draft"
          :loading="loading"
          :preview="preview"
          :can-send="chat.canSend.value"
          :busy-label="chat.operationLabel.value"
          @send="chat.send()"
          @knowledge="chat.navigate('knowledge')"
        />
      </template>
      <section v-else-if="page === 'knowledge'" class="knowledge-page">
        <div class="page-heading">
          <h2>购物帮助</h2>
          <p>
            {{
              chat.knowledgeLoading.value && !knowledge.length
                ? "正在读取常见问题"
                : `演示商店 · ${knowledge.length} 条常见问题`
            }}
          </p>
          <AsyncButton
            v-if="!preview"
            class="text-button"
            :busy="chat.knowledgeLoading.value"
            busy-label="正在刷新"
            @click="chat.refreshKnowledge()"
            ><RefreshCw :size="16" />刷新知识库</AsyncButton
          >
        </div>
        <ProgressNotice
          v-if="chat.knowledgeLoading.value"
          label="正在加载购物帮助"
        />
        <div
          v-if="chat.knowledgeError.value"
          class="inline-notice danger service-recovery"
          role="alert"
        >
          <span
            >{{ chat.knowledgeError.value
            }}{{ knowledge.length ? " 当前保留上次加载的内容。" : "" }}</span
          ><AsyncButton
            class="text-button"
            :busy="chat.knowledgeLoading.value"
            busy-label="正在重试"
            @click="chat.refreshKnowledge()"
            >重试加载知识库</AsyncButton
          >
        </div>
        <label class="knowledge-search"
          >搜索<input
            :value="search"
            placeholder="例如：退款、发货、发票"
            @input="
              chat.findKnowledge(($event.target as HTMLInputElement).value)
            "
        /></label>
        <p
          v-if="
            !chat.filteredKnowledge.value.length &&
            !chat.knowledgeLoading.value &&
            !chat.knowledgeError.value
          "
          class="empty-copy"
        >
          没有找到相关条目。
        </p>
        <button
          v-for="item in chat.filteredKnowledge.value"
          :key="item.id"
          class="knowledge-row"
          :disabled="loading"
          @click="chat.suggest(item.question)"
        >
          <BookOpen :size="20" /><span
            ><strong>{{ item.title }}</strong
            ><small>{{ item.answer }}</small></span
          ><ChevronRight :size="17" />
        </button>
      </section>
      <TaskBoard
        v-else-if="page === 'tasks'"
        :items="todoItems"
        :overdue-count="overdueCount"
        :preview="preview"
        :error="todoError"
        :can-retry="todos.canRetry.value"
        :create-todo="(input, onSaved) => todos.add(input, true, onSaved)"
        :toggle-todo="todos.toggle"
        :remove-todo="todos.remove"
        :retry="todos.retry"
        :reload="todos.reload"
      />
      <ProductBrowser
        v-else-if="page === 'products'"
        :initial-category="browseCategory"
        :chat-busy="loading || preview"
        @consult="chat.selectProduct"
      />
      <ModelComparison
        v-else-if="page === 'compare'"
        :models="models"
        :models-loading="chat.modelsLoading.value"
        :models-error="chat.modelsError.value"
        @refresh="chat.refreshModels()"
      />
      <ExperimentPanel
        v-else
        :data="experiments"
        :loading="experimentLoading"
        :latency="latency"
        :collections="experimentCollections"
        :selected-collection="selectedCollection"
        @refresh="chat.refreshExperiments"
        @collection="chat.selectCollection"
      />
      <div
        v-if="page === 'experiments' && chat.experimentCatalogError.value"
        class="inline-notice warning service-recovery"
        role="alert"
      >
        <span>实验目录未能刷新：{{ chat.experimentCatalogError.value }}</span
        ><AsyncButton
          class="text-button"
          :busy="experimentLoading"
          busy-label="正在重试"
          @click="chat.refreshExperiments"
          >重试加载目录</AsyncButton
        >
      </div>
    </main>
    <ConversationDetails
      v-if="detailsOpen"
      @close="detailsOpen = false"
      @suggest="chat.suggest"
    />
    <ProductDetailDialog
      v-if="productDetailId"
      :key="productDetailId"
      :product-id="productDetailId"
      :can-consult="false"
      @close="productDetailId = undefined"
    />
    <SourceDialog
      v-if="selectedSource"
      :source="selectedSource"
      @close="selectedSource = undefined"
    />
    <div
      v-if="aboutOpen"
      class="modal-backdrop"
      @click.self="aboutOpen = false"
    >
      <section
        ref="aboutPanel"
        class="about-dialog"
        role="dialog"
        aria-modal="true"
        aria-label="关于 subeach"
      >
        <button
          class="dialog-close"
          aria-label="关闭关于"
          @click="aboutOpen = false"
        >
          <X :size="18" />
        </button>
        <img
          class="about-logo"
          src="/assets/subeach-logo.png"
          alt=""
          width="64"
          height="64"
        />
        <h2>subeach</h2>
        <p>购物问题，随时聊聊。</p>
        <p class="muted">咨询 · 商品 · 待办</p>
      </section>
    </div>
  </div>
  <FeedbackHost />
</template>
