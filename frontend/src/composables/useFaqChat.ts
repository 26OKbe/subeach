import { computed, onMounted, onUnmounted, ref, watch } from "vue";
import { api, errorMessage, isRequestCancelled } from "../api/client";
import { useFeedback } from "./useFeedback";
import type {
  Product,
  Choice,
  Faq,
  ModelInfo,
  Experiments,
  OnlineLatency,
  ExperimentCollection,
} from "../api/client";
import type { Message, Page } from "../types/chat";
const previewMessages: Message[] = [
  { id: "sample-1", role: "user", text: "我的退款什么时候能到账？" },
  {
    id: "sample-2",
    role: "assistant",
    text: "我来帮你看看。你已经提交退款申请了吗？",
  },
  { id: "sample-3", role: "user", text: "已经提交啦，页面显示审核通过。" },
  {
    id: "sample-4",
    role: "assistant",
    text: "可以先去「订单详情 → 售后进度」看看退款状态。\n\n如果已经显示退款成功，请留意原支付渠道的到账通知。具体时间以订单页面和支付渠道的提示为准。",
    response: {
      requestId: "preview",
      sessionId: "preview",
      action: "answer",
      answer: "",
      sources: [
        {
          faqId: "refund-status",
          title: "退款进度与到账",
          sourceLabel: "课程演示商店 · 退款说明",
          sourceType: "synthetic-demo",
          version: "seed-v1",
        },
      ],
      modelVersion: "preview",
      knowledgeVersion: "seed-v1",
      latencyMs: 0,
      options: [],
      stage: "visual-preview",
    },
  },
];
export function useFaqChat() {
  const { notify, reportError } = useFeedback();
  const params = new URLSearchParams(location.search);
  const preview = params.get("preview") === "1";
  const page = ref<Page>("chat");
  const unreadCount = ref(0);
  const messages = ref<Message[]>(
    preview && params.get("empty") !== "1"
      ? structuredClone(previewMessages)
      : [],
  );
  const draft = ref("");
  const selectedProduct = ref<Pick<Product, "id" | "title">>();
  const operation = ref<"send" | "reset" | "switch-model">();
  const loading = computed(() => !!operation.value);
  const sending = computed(() => operation.value === "send");
  const pendingModelId = ref("");
  const error = ref("");
  const search = ref("");
  const knowledge = ref<Faq[]>([]);
  const knowledgeLoading = ref(false);
  const knowledgeError = ref("");
  const sessionId = ref<string>();
  const models = ref<ModelInfo[]>([]);
  const modelsLoading = ref(false);
  const modelsError = ref("");
  const selectedModelId = ref("bm25");
  const connection = computed(() =>
    preview
      ? "界面预览"
      : knowledgeLoading.value || modelsLoading.value
        ? "连接中"
        : knowledgeError.value || modelsError.value
          ? "连接失败"
          : "在线",
  );
  const experiments = ref<Experiments>({
    status: "not-run",
    runs: [],
    message: "实验还没有运行，不展示预填指标。",
  });
  const experimentLoading = ref(false);
  const experimentCatalogError = ref("");
  const latency = ref<OnlineLatency>();
  const experimentCollections = ref<ExperimentCollection[]>([]);
  const selectedCollection = ref("webfaq-probe");
  const activeTitle = computed(
    () =>
      messages.value.find((item) => item.role === "user")?.text ?? "新的咨询",
  );
  const filteredKnowledge = computed(() =>
    knowledge.value.filter((item) =>
      `${item.title}${item.category}${item.answer}`.includes(search.value),
    ),
  );
  const lastResponse = computed(
    () => [...messages.value].reverse().find((item) => item.response)?.response,
  );
  const canSend = computed(
    () =>
      !loading.value &&
      (preview ||
        models.value.some(
          (model) =>
            model.id === selectedModelId.value && model.status === "ready",
        )),
  );
  const operationLabel = computed(() =>
    operation.value === "reset"
      ? "正在新建咨询"
      : operation.value === "switch-model"
        ? "正在切换回答模型"
        : "正在查找相关说明",
  );
  const failedMessages = new Map<string, Parameters<typeof api.chat>[0]>();
  const controllers = new Set<AbortController>();
  let disposed = false;

  function beginRequest() {
    const controller = new AbortController();
    controllers.add(controller);
    return controller;
  }
  function markRepliesRead() {
    if (page.value === "chat" && document.visibilityState === "visible")
      unreadCount.value = 0;
  }
  watch(page, markRepliesRead);

  async function submitMessage(
    body: Parameters<typeof api.chat>[0],
    message: Message,
  ): Promise<boolean> {
    if (loading.value || disposed) return false;
    const controller = beginRequest();
    operation.value = "send";
    message.delivery = "sending";
    message.error = undefined;
    error.value = "";
    try {
      const response = await api.chat(body, controller.signal);
      if (disposed) return false;
      sessionId.value = response.sessionId;
      const productSource = response.sources.find(
        (source) => source.sourceType === "product",
      );
      if (productSource && !body.productId && !selectedProduct.value) {
        selectedProduct.value = {
          id: productSource.faqId,
          title: productSource.title,
        };
      }
      message.delivery = "sent";
      failedMessages.delete(message.id);
      messages.value.push({
        id: response.requestId,
        role: "assistant",
        text: response.answer,
        response,
      });
      if (draft.value.trim() === body.message) draft.value = "";
      if (page.value !== "chat" || document.visibilityState !== "visible")
        unreadCount.value += 1;
      return true;
    } catch (cause) {
      if (disposed || isRequestCancelled(cause)) return false;
      message.delivery = "failed";
      message.error = errorMessage(cause);
      failedMessages.set(message.id, body);
      if (!draft.value) draft.value = body.message;
      error.value = reportError(cause, {
        title: "消息未能完成",
        retry: () => retryMessage(message.id),
      });
      return false;
    } finally {
      controllers.delete(controller);
      if (!disposed) operation.value = undefined;
    }
  }

  async function send(choice?: Choice, question?: string) {
    if (preview) {
      notify("这是界面预览，示例对话不调用模型。", "info");
      return;
    }
    const text = (choice?.label ?? question ?? draft.value).trim();
    if (!text || loading.value) return;
    if (!canSend.value) {
      error.value = "回答模型尚未就绪，请刷新模型列表后再试。";
      return;
    }
    const lastUserMessage = [...messages.value]
      .reverse()
      .find((item) => item.role === "user");
    const previousRequest = lastUserMessage
      ? failedMessages.get(lastUserMessage.id)
      : undefined;
    if (
      !choice &&
      lastUserMessage?.delivery === "failed" &&
      previousRequest?.message === text &&
      previousRequest.modelId === selectedModelId.value &&
      previousRequest.productId === selectedProduct.value?.id
    ) {
      if (!question || draft.value.trim() === text) draft.value = "";
      await submitMessage(previousRequest, lastUserMessage);
      return;
    }
    const body = {
      message: text,
      sessionId: sessionId.value,
      modelId: selectedModelId.value,
      clarificationId: choice ? lastResponse.value?.clarificationId : undefined,
      optionId: choice?.id,
      productId: selectedProduct.value?.id,
    };
    const message: Message = {
      id: crypto.randomUUID(),
      role: "user",
      text,
      delivery: "sending",
    };
    message.productTitle = selectedProduct.value?.title;
    messages.value.push(message);
    if (!question || draft.value.trim() === text) draft.value = "";
    // Use the reactive instance so message-level delivery changes render immediately.
    await submitMessage(body, messages.value[messages.value.length - 1]!);
  }
  async function retryMessage(id: string) {
    const body = failedMessages.get(id);
    const message = messages.value.find((item) => item.id === id);
    if (!body || !message || loading.value || disposed) return false;
    return submitMessage(body, message);
  }
  function clearSession() {
    messages.value = [];
    draft.value = "";
    error.value = "";
    failedMessages.clear();
    sessionId.value = undefined;
    selectedProduct.value = undefined;
    unreadCount.value = 0;
  }
  async function reset() {
    if (loading.value || disposed) return false;
    if (preview) {
      clearSession();
      page.value = "chat";
      notify("已开始新的咨询");
      return true;
    }
    const controller = beginRequest();
    operation.value = "reset";
    error.value = "";
    try {
      await api.reset(controller.signal);
      if (disposed) return false;
      clearSession();
      page.value = "chat";
      notify("已开始新的咨询");
      return true;
    } catch (cause) {
      if (!disposed && !isRequestCancelled(cause))
        error.value = reportError(cause, {
          title: "新建咨询失败",
          retry: reset,
        });
      return false;
    } finally {
      controllers.delete(controller);
      if (!disposed) operation.value = undefined;
    }
  }
  async function selectModel(id: string) {
    if (
      loading.value ||
      disposed ||
      id === selectedModelId.value ||
      !models.value.some((model) => model.id === id && model.status === "ready")
    )
      return false;
    const controller = beginRequest();
    operation.value = "switch-model";
    pendingModelId.value = id;
    error.value = "";
    try {
      await api.reset(controller.signal);
      if (disposed) return false;
      clearSession();
      selectedModelId.value = id;
      notify(
        `已切换至${models.value.find((model) => model.id === id)?.label ?? "所选模型"}，开始新的咨询`,
      );
      return true;
    } catch (cause) {
      if (!disposed && !isRequestCancelled(cause))
        error.value = reportError(cause, {
          title: "模型切换失败",
          retry: () => selectModel(id),
        });
      return false;
    } finally {
      controllers.delete(controller);
      if (!disposed) {
        operation.value = undefined;
        pendingModelId.value = "";
      }
    }
  }
  async function refreshModels(silent = false) {
    if (modelsLoading.value || disposed) return false;
    const controller = beginRequest();
    modelsLoading.value = true;
    modelsError.value = "";
    try {
      const result = await api.models(controller.signal);
      if (disposed) return false;
      models.value = result.items;
      if (!silent)
        notify(
          result.items.some((model) => model.status === "ready")
            ? "模型列表已更新"
            : "模型列表已更新，目前暂无就绪模型",
          result.items.some((model) => model.status === "ready")
            ? "success"
            : "warning",
        );
      return true;
    } catch (cause) {
      if (!disposed && !isRequestCancelled(cause))
        modelsError.value = reportError(cause, {
          title: "模型列表加载失败",
          retry: () => refreshModels(),
          ...(silent ? { blocking: false } : {}),
        });
      return false;
    } finally {
      controllers.delete(controller);
      if (!disposed) modelsLoading.value = false;
    }
  }
  async function refreshKnowledge(silent = false) {
    if (knowledgeLoading.value || disposed) return false;
    const controller = beginRequest();
    knowledgeLoading.value = true;
    knowledgeError.value = "";
    try {
      const result = await api.knowledge(controller.signal);
      if (disposed) return false;
      knowledge.value = result.items;
      if (!silent) notify(`购物帮助已更新，共 ${result.items.length} 条`);
      return true;
    } catch (cause) {
      if (!disposed && !isRequestCancelled(cause))
        knowledgeError.value = reportError(cause, {
          title: "购物帮助加载失败",
          retry: () => refreshKnowledge(),
          ...(silent ? { blocking: false } : {}),
        });
      return false;
    } finally {
      controllers.delete(controller);
      if (!disposed) knowledgeLoading.value = false;
    }
  }
  async function refreshExperiments() {
    if (experimentLoading.value || disposed || preview) return false;
    const controller = beginRequest();
    experimentLoading.value = true;
    experimentCatalogError.value = "";
    try {
      try {
        const catalog = await api.experimentCatalog(controller.signal);
        if (disposed) return false;
        experimentCollections.value = catalog.items;
        if (!catalog.items.some((item) => item.id === selectedCollection.value))
          selectedCollection.value = catalog.defaultId;
      } catch (cause) {
        if (disposed || isRequestCancelled(cause)) return false;
        experimentCatalogError.value = errorMessage(cause);
      }
      const collection = selectedCollection.value;
      const [offline, online] = await Promise.allSettled([
        api.experiments(collection, controller.signal),
        api.latency(controller.signal),
      ]);
      if (disposed) return false;
      experiments.value =
        offline.status === "fulfilled"
          ? offline.value
          : {
              status: "unavailable",
              runs: [],
              message: errorMessage(offline.reason),
            };
      latency.value =
        online.status === "fulfilled"
          ? online.value
          : {
              status: "unavailable",
              runs: [],
              message: errorMessage(online.reason),
            };
      if (offline.status === "rejected")
        reportError(offline.reason, {
          title: "实验结果加载失败",
          retry: refreshExperiments,
        });
      else if (online.status === "rejected" || experimentCatalogError.value)
        notify("部分实验记录暂时无法读取，可在页面内重试。", "warning");
      else notify("实验记录已刷新", "info");
      return offline.status === "fulfilled";
    } finally {
      controllers.delete(controller);
      if (!disposed) experimentLoading.value = false;
    }
  }
  async function selectCollection(id: string) {
    if (
      experimentLoading.value ||
      id === selectedCollection.value ||
      !experimentCollections.value.some((item) => item.id === id)
    )
      return;
    selectedCollection.value = id;
    experiments.value = { status: "loading", runs: [] };
    await refreshExperiments();
  }
  async function navigate(target: Page) {
    page.value = target;
    if (target === "experiments") await refreshExperiments();
    if (target === "compare" && !preview) await refreshModels(true);
  }
  function selectProduct(product?: Product) {
    if (disposed || loading.value || preview) return;
    selectedProduct.value = product;
    page.value = "chat";
  }
  function suggest(text: string) {
    if (loading.value) return;
    page.value = "chat";
    draft.value = text;
    notify("问题已填入输入框，点击发送即可。", "info");
  }
  function findKnowledge(value: string) {
    search.value = value;
    page.value = "knowledge";
  }
  async function reconnect() {
    if (modelsLoading.value || knowledgeLoading.value) return false;
    const results = await Promise.all([refreshKnowledge(), refreshModels()]);
    return results.every(Boolean);
  }
  onMounted(async () => {
    document.addEventListener("visibilitychange", markRepliesRead);
    if (!preview)
      await Promise.all([refreshKnowledge(true), refreshModels(true)]);
  });
  onUnmounted(() => {
    disposed = true;
    for (const controller of controllers) controller.abort();
    controllers.clear();
    document.removeEventListener("visibilitychange", markRepliesRead);
  });
  return {
    preview,
    unreadCount,
    page,
    messages,
    draft,
    operation,
    loading,
    sending,
    pendingModelId,
    operationLabel,
    canSend,
    error,
    search,
    knowledge,
    knowledgeLoading,
    knowledgeError,
    refreshKnowledge,
    reconnect,
    connection,
    activeTitle,
    filteredKnowledge,
    models,
    modelsLoading,
    modelsError,
    selectedModelId,
    selectModel,
    refreshModels,
    experiments,
    refreshExperiments,
    experimentLoading,
    experimentCatalogError,
    experimentCollections,
    selectedCollection,
    selectCollection,
    latency,
    send,
    retryMessage,
    selectedProduct,
    selectProduct,
    askProduct: (question: string) => send(undefined, question),
    choose: send,
    reset,
    navigate,
    suggest,
    findKnowledge,
  };
}
