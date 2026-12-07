export interface Source {
  faqId: string;
  title: string;
  sourceLabel: string;
  sourceType: string;
  version: string;
}
export interface Choice {
  id: string;
  label: string;
}
export interface ChatResponse {
  requestId: string;
  sessionId: string;
  action: "answer" | "clarify" | "refuse" | "handoff";
  answer: string;
  sources: Source[];
  modelVersion: string;
  knowledgeVersion: string;
  latencyMs: number;
  clarificationId?: string;
  options: Choice[];
  stage: string;
}
export interface Faq {
  id: string;
  title: string;
  question: string;
  category: string;
  answer: string;
  sourceLabel: string;
  sourceType: string;
  version: string;
}
export interface ModelInfo {
  id: string;
  label: string;
  status: string;
  modelVersion?: string;
  stage?: string;
  calibrated?: boolean;
}
export interface ComparisonItem {
  modelId: string;
  label: string;
  status: "ok" | "error";
  response?: ChatResponse;
  error?: string;
}
export interface BenchmarkRun {
  modelId: string;
  label: string;
  recallAt1: number | null;
  recallAt5: number | null;
  mrrAt10: number | null;
  ndcgAt10: number | null;
  hitAt1?: number | null;
  hitAt5?: number | null;
  exactHitAt1?: number | null;
  eligibleExactQueries?: number;
  withoutExactQueries?: number;
  meanQueryLatencyMs?: number | null;
  device?: string;
  parameters?: number | null;
  trainingSeconds?: number | null;
}
export interface Experiments {
  status: string;
  stage?: string;
  message?: string;
  notice?: string;
  candidateProtocol?: string;
  meanCandidates?: number;
  metricDefinitions?: Record<string, string>;
  dataset?: {
    name: string;
    split: string;
    queryCount: number;
    corpusCount: number;
    hash?: string | Record<string, string>;
    task?: string;
    language?: string;
    meanCandidates?: number;
  };
  runs: BenchmarkRun[];
  methodSummary?: MethodSeedSummary[];
}
export interface SeedMetricEstimate {
  observed: number;
  expected: number;
  complete: boolean;
  mean: number | null;
  sample_sd_ddof1: number | null;
}
export interface MethodSeedSummary {
  method: string;
  declared_seeds: number[];
  summary: Record<
    "ndcg@10" | "exact_hit@1" | "exact_mrr@10",
    SeedMetricEstimate
  >;
}
export interface ExperimentCollection {
  id: string;
  label: string;
  stage: string;
  status?: string;
}
export interface Product {
  id: string;
  title: string;
  brand: string;
  description: string;
  locale: string;
  sourceUrl: string;
  sourceDataset: string;
  datasetRevision: string;
  snapshotNote: string;
  attributes: Record<string, string>;
}
export interface ProductResults {
  status: string;
  items: Product[];
  total: number;
  catalogTotal: number;
  offset: number;
  limit: number;
  searchMethod: string;
  modelId: string;
  modelVersion: string;
  resultKind: "matches" | "ranked-candidates";
  notice: string;
}
export interface OnlineLatency {
  status: string;
  stage?: string;
  notice?: string;
  message?: string;
  benchmark?: {
    queryCount: number;
    measuredPerModel: number;
    warmupPerModel: number;
    concurrency: number;
    cpuThreads: number;
    completedAt: string;
  };
  runs: Array<{
    modelId: string;
    label: string;
    measuredCount: number;
    successfulCount: number;
    errorCount: number;
    meanMs: number | null;
    p50Ms: number | null;
    p95Ms: number | null;
  }>;
}
export type ApiErrorKind =
  | "network"
  | "timeout"
  | "server"
  | "http"
  | "invalid-response"
  | "cancelled";

export class ApiError extends Error {
  constructor(
    message: string,
    public readonly kind: ApiErrorKind,
    public readonly status?: number,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

export function errorMessage(error: unknown): string {
  return error instanceof Error && error.message
    ? error.message
    : "操作未完成，请稍后重试。";
}

export function isRequestCancelled(error: unknown): boolean {
  return error instanceof ApiError && error.kind === "cancelled";
}

type ResponseCheck = (value: unknown) => boolean;

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}
function hasStrings(
  value: unknown,
  keys: readonly string[],
): value is Record<string, unknown> {
  return isRecord(value) && keys.every((key) => typeof value[key] === "string");
}
function isList(value: unknown, check: ResponseCheck): boolean {
  return Array.isArray(value) && value.every(check);
}
function itemsOf(check: ResponseCheck): ResponseCheck {
  return (value) => isRecord(value) && isList(value.items, check);
}
const isModel: ResponseCheck = (value) =>
  hasStrings(value, ["id", "label", "status"]);
const isSource: ResponseCheck = (value) =>
  hasStrings(value, ["faqId", "title", "sourceLabel", "sourceType", "version"]);
const isChoice: ResponseCheck = (value) => hasStrings(value, ["id", "label"]);
const isFaq: ResponseCheck = (value) =>
  hasStrings(value, [
    "id",
    "title",
    "question",
    "category",
    "answer",
    "sourceLabel",
    "sourceType",
    "version",
  ]);
function isChat(value: unknown): boolean {
  return (
    hasStrings(value, [
      "requestId",
      "sessionId",
      "answer",
      "modelVersion",
      "knowledgeVersion",
    ]) &&
    ["answer", "clarify", "refuse", "handoff"].some(
      (action) => action === value.action,
    ) &&
    typeof value.latencyMs === "number" &&
    Number.isFinite(value.latencyMs) &&
    isList(value.sources, isSource) &&
    isList(value.options, isChoice) &&
    (value.clarificationId == null || typeof value.clarificationId === "string")
  );
}
function isComparison(value: unknown): boolean {
  return (
    hasStrings(value, ["modelId", "label"]) &&
    (value.status === "ok" || value.status === "error") &&
    (value.error == null || typeof value.error === "string") &&
    (value.response == null ? value.status === "error" : isChat(value.response))
  );
}
function isProduct(value: unknown): boolean {
  return (
    hasStrings(value, [
      "id",
      "title",
      "brand",
      "description",
      "locale",
      "sourceUrl",
      "sourceDataset",
      "datasetRevision",
      "snapshotNote",
    ]) &&
    isRecord(value.attributes) &&
    Object.values(value.attributes).every(
      (attribute) => typeof attribute === "string",
    )
  );
}
function isProductResults(value: unknown): boolean {
  return (
    hasStrings(value, [
      "status",
      "searchMethod",
      "modelId",
      "modelVersion",
      "notice",
    ]) &&
    isList(value.items, isProduct) &&
    ["total", "catalogTotal", "offset", "limit"].every(
      (key) =>
        typeof value[key] === "number" &&
        Number.isFinite(value[key]) &&
        value[key] >= 0,
    ) &&
    typeof value.limit === "number" &&
    value.limit > 0 &&
    (value.resultKind === "matches" || value.resultKind === "ranked-candidates")
  );
}
function optionalNumbers(
  value: Record<string, unknown>,
  keys: readonly string[],
): boolean {
  // Missing/null metrics are legitimate and render as an em dash, never as zero.
  return keys.every(
    (key) =>
      value[key] == null ||
      (typeof value[key] === "number" && Number.isFinite(value[key])),
  );
}
function isBenchmarkRun(value: unknown): boolean {
  return (
    hasStrings(value, ["modelId", "label"]) &&
    optionalNumbers(value, [
      "recallAt1",
      "recallAt5",
      "mrrAt10",
      "ndcgAt10",
      "hitAt1",
      "hitAt5",
      "exactHitAt1",
      "meanQueryLatencyMs",
      "parameters",
    ])
  );
}
function isExperiments(value: unknown): boolean {
  return (
    hasStrings(value, ["status"]) &&
    (value.stage == null || typeof value.stage === "string") &&
    isList(value.runs, isBenchmarkRun) &&
    (value.dataset == null || hasStrings(value.dataset, ["name", "split"])) &&
    (value.methodSummary == null || isList(value.methodSummary, isSeedSummary))
  );
}
function isSeedSummary(value: unknown): boolean {
  if (
    !hasStrings(value, ["method"]) ||
    !Array.isArray(value.declared_seeds) ||
    !value.declared_seeds.length ||
    !value.declared_seeds.every((seed) => Number.isSafeInteger(seed)) ||
    new Set(value.declared_seeds).size !== value.declared_seeds.length ||
    !isRecord(value.summary)
  )
    return false;
  const expected = value.declared_seeds.length;
  const summary = value.summary;
  return ["ndcg@10", "exact_hit@1", "exact_mrr@10"].every((key) => {
    const metric = summary[key];
    if (
      !isRecord(metric) ||
      !Number.isSafeInteger(metric.observed) ||
      typeof metric.observed !== "number" ||
      metric.observed < 0 ||
      metric.observed > expected ||
      metric.expected !== expected ||
      metric.complete !== (metric.observed === expected)
    )
      return false;
    if (!metric.complete)
      return metric.mean === null && metric.sample_sd_ddof1 === null;
    return (
      typeof metric.mean === "number" &&
      Number.isFinite(metric.mean) &&
      metric.mean >= 0 &&
      metric.mean <= 1 &&
      (expected === 1
        ? metric.sample_sd_ddof1 === null
        : typeof metric.sample_sd_ddof1 === "number" &&
          Number.isFinite(metric.sample_sd_ddof1) &&
          metric.sample_sd_ddof1 >= 0)
    );
  });
}
function isLatency(value: unknown): boolean {
  return (
    hasStrings(value, ["status"]) &&
    isList(
      value.runs,
      (run) =>
        hasStrings(run, ["modelId", "label"]) &&
        optionalNumbers(run, [
          "meanMs",
          "p50Ms",
          "p95Ms",
          "measuredCount",
          "successfulCount",
          "errorCount",
        ]),
    )
  );
}

async function request<T>(
  url: string,
  check: ResponseCheck,
  init?: RequestInit,
  timeoutMs = 15000,
): Promise<T> {
  const controller = new AbortController();
  let timedOut = false;
  const externalSignal = init?.signal;
  const abort = () => controller.abort();
  if (externalSignal?.aborted) controller.abort();
  else externalSignal?.addEventListener("abort", abort, { once: true });
  const timeout = setTimeout(() => {
    timedOut = true;
    controller.abort();
  }, timeoutMs);
  try {
    const response = await fetch(`/api/v1${url}`, {
      ...init,
      credentials: "same-origin",
      signal: controller.signal,
      headers: { "Content-Type": "application/json", ...init?.headers },
    });
    // Proxies sometimes return HTML for failures. Never expose a JSON parse error or that page.
    const raw = await response.text();
    let result: unknown;
    try {
      result = raw ? JSON.parse(raw) : null;
    } catch {
      result = undefined;
    }
    if (!response.ok) {
      if (response.status >= 500)
        throw new ApiError(
          "服务暂时不可用，你的输入已保留，请稍后重试。",
          "server",
          response.status,
        );
      const messages: Record<number, string> = {
        400: "提交内容不符合要求，请检查输入后重试。",
        401: "登录状态已失效，请重新登录后再试。",
        403: "当前操作没有访问权限。",
        404: "请求的内容暂时不可用，请刷新后重试。",
        409: "当前状态已变化，请刷新后重试。",
        413: "提交内容过长，请缩短后重试。",
        422: "提交内容不符合要求，请检查输入后重试。",
        429: "操作过于频繁，请稍等片刻再试。",
      };
      throw new ApiError(
        messages[response.status] ?? "请求未完成，请稍后重试。",
        "http",
        response.status,
      );
    }
    // Check before committing any response to reactive state. A valid JSON body
    // can still be a proxy error object or an incompatible API response.
    if (!check(result))
      throw new ApiError(
        "服务返回了无法识别的内容，请稍后重试。",
        "invalid-response",
      );
    return result as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    if (controller.signal.aborted)
      throw new ApiError(
        timedOut ? "等待回复超时，你的输入已保留，可以重试。" : "操作已取消。",
        timedOut ? "timeout" : "cancelled",
      );
    throw new ApiError("无法连接服务，请检查网络后重试。", "network");
  } finally {
    clearTimeout(timeout);
    externalSignal?.removeEventListener("abort", abort);
  }
}
export const api = {
  chat: (
    body: {
      message: string;
      sessionId?: string;
      clarificationId?: string;
      optionId?: string;
      modelId: string;
      productId?: string;
    },
    signal?: AbortSignal,
  ) =>
    request<ChatResponse>("/chat", isChat, {
      method: "POST",
      body: JSON.stringify(body),
      signal,
    }),
  reset: (signal?: AbortSignal) =>
    request<{ status: string }>(
      "/session",
      (value) => hasStrings(value, ["status"]),
      { method: "DELETE", signal },
    ),
  knowledge: (signal?: AbortSignal) =>
    request<{ items: Faq[]; total: number; version: string }>(
      "/knowledge",
      itemsOf(isFaq),
      {
        signal,
      },
    ),
  models: (signal?: AbortSignal) =>
    request<{ items: ModelInfo[] }>("/models", itemsOf(isModel), { signal }),
  compare: (message: string, modelIds: string[], signal?: AbortSignal) =>
    request<{
      items: ComparisonItem[];
      knowledgeVersion: string;
      notice: string;
    }>(
      "/compare",
      itemsOf(isComparison),
      { method: "POST", body: JSON.stringify({ message, modelIds }), signal },
      45000,
    ),
  experimentCatalog: (signal?: AbortSignal) =>
    request<{ items: ExperimentCollection[]; defaultId: string }>(
      "/experiments/catalog",
      (value) =>
        hasStrings(value, ["defaultId"]) &&
        isList(value.items, (item) => hasStrings(item, ["id", "label"])),
      { signal },
    ),
  experiments: (collection = "webfaq-probe", signal?: AbortSignal) =>
    request<Experiments>(
      `/experiments?collection=${encodeURIComponent(collection)}`,
      isExperiments,
      { signal },
    ),
  product: (id: string, signal?: AbortSignal) =>
    request<Product>(
      `/products/${encodeURIComponent(id)}`,
      (value) => isProduct(value) && isRecord(value) && value.id === id,
      { signal },
    ),
  productModels: (signal?: AbortSignal) =>
    request<{ items: ModelInfo[] }>("/products/models", itemsOf(isModel), {
      signal,
    }),
  products: (
    query: string,
    offset = 0,
    modelId = "bm25-product",
    signal?: AbortSignal,
    category = "",
  ) =>
    request<ProductResults>(
      `/products?q=${encodeURIComponent(query)}&offset=${offset}&limit=12&modelId=${encodeURIComponent(modelId)}${category ? "&category=" + encodeURIComponent(category) : ""}`,
      isProductResults,
      { signal },
    ),
  latency: (signal?: AbortSignal) =>
    request<OnlineLatency>("/benchmarks/latency", isLatency, { signal }),
};
