const locales = ["us", "es", "jp"] as const;
export type Market = (typeof locales)[number];
export const markets: Record<Market, { title: string; host: string }> = {
  us: { title: "美国", host: "www.amazon.com" },
  es: { title: "西班牙", host: "www.amazon.es" },
  jp: { title: "日本", host: "www.amazon.co.jp" },
};
export type Totals = { queries: number; products: number; pairs: number };
export type Entry = [
  id: number,
  query: string,
  count: number,
  chunk: string | number,
];
export type Label = "E" | "S" | "C" | "I";
export type Candidate = [
  example: number,
  asin: string,
  title: string | null,
  brand: string | null,
  color: string | null,
  label: Label,
  small: number | boolean,
  bge: number | null,
  bm25: number | null,
];

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function natural(value: unknown): value is number {
  return Number.isSafeInteger(value) && Number(value) >= 0;
}

function totals(value: unknown): value is Totals {
  return (
    record(value) &&
    natural(value.queries) &&
    natural(value.products) &&
    natural(value.pairs)
  );
}

function entry(value: unknown): value is Entry {
  return (
    Array.isArray(value) &&
    natural(value[0]) &&
    typeof value[1] === "string" &&
    natural(value[2]) &&
    (natural(value[3]) ||
      (typeof value[3] === "string" && /^[\w-]+$/.test(value[3])))
  );
}

function candidate(value: unknown): value is Candidate {
  return (
    Array.isArray(value) &&
    value.length >= 9 &&
    natural(value[0]) &&
    typeof value[1] === "string" &&
    value.slice(2, 5).every((v) => v === null || typeof v === "string") &&
    ["E", "S", "C", "I"].includes(value[5]) &&
    [0, 1, true, false].includes(value[6]) &&
    value.slice(7, 9).every((v) => v === null || (natural(v) && v > 0))
  );
}

async function load(
  path: string,
  parent: AbortSignal,
  folder = "data",
): Promise<unknown> {
  const abort = new AbortController();
  const cancel = () => abort.abort();
  parent.addEventListener("abort", cancel, { once: true });
  const timer = window.setTimeout(cancel, 30_000);
  try {
    if (parent.aborted) abort.abort();
    const response = await fetch("/esci-tests/" + folder + "/" + path, {
      signal: abort.signal,
    });
    if (!response.ok) throw new Error("数据读取失败");
    return await response.json();
  } finally {
    clearTimeout(timer);
    parent.removeEventListener("abort", cancel);
  }
}

export async function loadManifest(signal: AbortSignal) {
  const data = await load("manifest.json", signal);
  if (!record(data) || !record(data.markets)) throw new Error("缺少站点清单");
  const result = {} as Record<Market, Totals>;
  for (const key of locales) {
    const info = data.markets[key];
    if (!totals(info)) throw new Error("站点计数无效");
    result[key] = info;
  }
  return result;
}

export async function loadBenchmarks(signal: AbortSignal) {
  const data = await load("benchmark.json", signal);
  if (!record(data)) throw new Error("评测摘要无效");
  const result: Partial<Record<Market, { neural: number; bm25: number }>> = {};
  for (const market of locales) {
    const entry = data[market];
    const full = record(entry) ? entry.full : undefined;
    if (!record(full)) continue;
    const metric = (run: unknown) =>
      record(run) &&
      typeof run.ndcg_at_10 === "number" &&
      run.ndcg_at_10 >= 0 &&
      run.ndcg_at_10 <= 1
        ? run.ndcg_at_10
        : null;
    const neural = metric(full.neural),
      bm25 = metric(full.bm25);
    if (neural !== null && bm25 !== null) result[market] = { neural, bm25 };
  }
  return result;
}

export async function loadIndex(
  market: Market,
  expected: number,
  signal: AbortSignal,
) {
  const data = await load(market + "/queries.json", signal);
  if (!Array.isArray(data) || data.length !== expected || !data.every(entry))
    throw new Error("查询目录不完整");
  return data as Entry[];
}

export async function loadChunk(
  market: Market,
  chunk: Entry[3],
  signal: AbortSignal,
) {
  const data = await load(market + "/" + chunk + ".json", signal);
  if (!record(data)) throw new Error("候选资料无效");
  return data;
}

export function readCandidates(
  chunk: Record<string, unknown>,
  row: Entry,
): Candidate[] {
  const data = chunk[String(row[0])];
  if (!Array.isArray(data) || data.length !== row[2] || !data.every(candidate))
    throw new Error("候选商品不完整");
  return data;
}

type CatalogPage = [first: string, last: string, count: number];
export type CatalogIndex = {
  total: number;
  pages: CatalogPage[];
  offsets: number[];
};
export type CatalogRow = [
  asin: string,
  title: string | null,
  brand: string | null,
  color: string | null,
  count: number,
  example: number | null,
];
export async function loadCatalogIndex(
  market: Market,
  signal: AbortSignal,
): Promise<CatalogIndex> {
  const data = await load(market + "/index.json", signal, "catalog");
  if (!record(data) || !natural(data.total) || !Array.isArray(data.pages))
    throw new Error("商品目录无效");
  const offsets: number[] = [];
  let sum = 0;
  let previous = "";
  for (const part of data.pages) {
    if (
      !Array.isArray(part) ||
      typeof part[0] !== "string" ||
      typeof part[1] !== "string" ||
      previous >= part[0] ||
      part[1] < part[0] ||
      !natural(part[2]) ||
      part[2] < 1
    )
      throw new Error("商品索引范围无效");
    offsets.push(sum);
    sum += part[2];
    previous = part[1];
  }
  if (sum !== data.total) throw new Error("商品索引不完整");
  return { total: data.total, pages: data.pages as CatalogPage[], offsets };
}

export async function loadCatalogPage(
  market: Market,
  chunk: number,
  index: CatalogIndex,
  signal: AbortSignal,
): Promise<CatalogRow[]> {
  const data = await load(market + "/" + chunk + ".json", signal, "catalog");
  const descriptor = index.pages[chunk];
  if (
    !descriptor ||
    !Array.isArray(data) ||
    data.length !== descriptor[2] ||
    !data.every(
      (row) =>
        Array.isArray(row) &&
        typeof row[0] === "string" &&
        row.slice(1, 4).every((v) => v === null || typeof v === "string") &&
        natural(row[4]) &&
        (row[5] === null || natural(row[5])),
    )
  )
    throw new Error("商品分块不完整");
  if (
    data[0][0] !== descriptor[0] ||
    data[data.length - 1][0] !== descriptor[1]
  )
    throw new Error("商品范围不一致");
  return data as CatalogRow[];
}
