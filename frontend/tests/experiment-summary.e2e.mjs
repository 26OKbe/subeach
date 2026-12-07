import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { mkdir, writeFile } from "node:fs/promises";
import { chromium } from "playwright-core";

const baseUrl = process.env.FAQ_TEST_URL ?? "http://127.0.0.1:5173";
const directory = new URL("../../work/frontend-summary/", import.meta.url);
const reportUrl = new URL("experiment-summary-tests.json", directory);
const results = [];
const methods = [
  "bm25-word",
  "bge-en-frozen",
  "bge-en-finetune",
  "bge-en-random-neg",
  "scratch-modern",
];
const metrics = ["ndcg@10", "exact_hit@1", "exact_mrr@10"];
const runTable =
  ".benchmark-table:not(.seed-summary-table):not(.latency-table)";
let browser;
let failure;

function formatted(metric) {
  if (!metric.complete || metric.mean === null) return "—";
  return metric.sample_sd_ddof1 === null
    ? metric.mean.toFixed(4)
    : `${metric.mean.toFixed(4)} ± ${metric.sample_sd_ddof1.toFixed(4)}`;
}

async function noOverflow(page) {
  assert.equal(
    await page.evaluate(
      () => document.documentElement.scrollWidth > innerWidth,
    ),
    false,
  );
  assert.equal(
    await page.locator(".seed-summary").evaluate((element) => {
      const box = element.getBoundingClientRect();
      return box.left >= 0 && box.right <= innerWidth;
    }),
    true,
    "The summary wrapper stays inside the mobile viewport; its table may scroll internally",
  );
}

async function scenario(name, source, task, options = {}) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    reducedMotion: "reduce",
    serviceWorkers: "block",
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  let detail;
  let error;
  try {
    detail = await task(page, context, options);
    assert.deepEqual(errors, []);
  } catch (cause) {
    error = cause;
  } finally {
    await context.close();
  }
  const result = {
    name,
    source,
    status: error ? "failed" : "passed",
    pageErrors: errors,
    ...detail,
    ...(error ? { error: error.stack ?? String(error) } : {}),
  };
  results.push(result);
  console.log(`${result.status.toUpperCase()}: ${name}`);
  if (error) throw error;
}

function estimate(observed, expected, mean, sd) {
  return {
    observed,
    expected,
    complete: observed === expected,
    mean,
    sample_sd_ddof1: sd,
  };
}

function summary(method, seeds, value) {
  return {
    method,
    declared_seeds: seeds,
    summary: Object.fromEntries(metrics.map((key) => [key, { ...value }])),
  };
}

// Explicit synthetic UI fixtures: never written to experiments/ or exposed as
// training evidence. All numerical zeros below are edge-case inputs only.
function fixture() {
  return {
    status: "training",
    stage: "product-search-development",
    notice:
      "UI 测试夹具：以下数据仅验证零值、空值与错误恢复，不是实际训练或模型结果。",
    dataset: {
      name: "UI 测试夹具",
      split: "fixture-only",
      queryCount: 0,
      corpusCount: 0,
    },
    runs: [
      {
        modelId: "fixture-zero",
        label: "UI 夹具 · 合法零分",
        recallAt1: 0,
        recallAt5: 0,
        mrrAt10: 0,
        ndcgAt10: 0,
        exactHitAt1: 0,
        meanQueryLatencyMs: 0,
      },
      {
        modelId: "fixture-pending",
        label: "UI 夹具 · 尚未完成",
        recallAt1: null,
        recallAt5: null,
        mrrAt10: null,
        ndcgAt10: null,
        exactHitAt1: null,
        meanQueryLatencyMs: null,
      },
    ],
    methodSummary: [
      summary("fixture-zero", [42, 43, 44], estimate(3, 3, 0, 0)),
      summary("fixture-pending", [42, 43, 44], estimate(2, 3, null, null)),
      summary("fixture-single", [42], estimate(1, 1, 0, null)),
    ],
  };
}

async function installFixtures(page, state) {
  state.requests = [];
  state.routeErrors = [];
  await page.route("**/api/v1/**", async (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname.replace("/api/v1", "");
    state.requests.push(pathname);
    if (/^\/products\/us%3A[A-Z0-9]+$/i.test(pathname)) {
      // This suite exercises the experiment panel; product details may be unavailable.
      await route.fulfill({status: 404, contentType: "application/json", body: "{}"});
      return;
    }
    let body;
    switch (pathname) {
      case "/models":
        body = {
          items: [{ id: "bm25", label: "UI fixture", status: "ready" }],
        };
        break;
      case "/knowledge":
        body = { items: [], total: 0, version: "ui-fixture-only" };
        break;
      case "/experiments/catalog":
        body = {
          defaultId: "ui-fixture-only",
          items: [
            {
              id: "ui-fixture-only",
              label: "UI 测试夹具",
              stage: "fixture-only",
            },
          ],
        };
        break;
      case "/experiments":
        body = state.payload;
        break;
      case "/benchmarks/latency":
        body = {
          status: "not-run",
          runs: [],
          message: "UI 测试夹具未测量延迟",
        };
        break;
      default:
        state.routeErrors.push(pathname);
        await route.abort();
        return;
    }
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(body),
    });
  });
}

async function openExperiments(page) {
  await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
  await page.getByRole("button", { name: "实验中心", exact: true }).click();
  await page.locator(".seed-summary-table tbody tr").first().waitFor();
}

try {
  await mkdir(directory, { recursive: true });
  browser = await chromium.launch({
    channel: process.env.FAQ_BROWSER_CHANNEL ?? "chrome",
    headless: true,
  });
  await scenario(
    "real development: five methods, hard-negative mean/SD, every run and initialization fallback",
    "Unmodified local backend esci-us-multiseed response; no intercepted requests",
    async (page) => {
      await page.goto(baseUrl, { waitUntil: "domcontentloaded" });
      await page.getByRole("button", { name: "实验中心", exact: true }).click();
      const select = page.getByLabel("实验数据集", { exact: true });
      await page.waitForFunction(() => {
        const element = document.querySelector(
          'select[aria-label="实验数据集"]',
        );
        return (
          element &&
          !element.disabled &&
          [...element.options].some(
            (option) => option.value === "esci-us-multiseed",
          )
        );
      });
      const incoming = page.waitForResponse((response) => {
        const url = new URL(response.url());
        return (
          url.pathname === "/api/v1/experiments" &&
          url.searchParams.get("collection") === "esci-us-multiseed"
        );
      });
      await select.selectOption("esci-us-multiseed");
      const response = await incoming;
      assert.equal(response.status(), 200);
      const data = await response.json();
      assert.equal(data.stage, "product-search-development");
      assert.equal(data.dataset.split, "development");
      assert.deepEqual(
        data.methodSummary.map((item) => item.method),
        methods,
      );
      assert.equal(data.officialTestUsed, false);
      await page.locator(".seed-summary-table tbody tr").nth(4).waitFor();
      assert.equal(
        await page.locator(".seed-summary-table tbody tr").count(),
        5,
      );
      for (const item of data.methodSummary) {
        const row = page.locator(
          `.seed-summary-table tr[data-method="${item.method}"]`,
        );
        const cells = row.locator("td");
        assert.equal(
          (await cells.nth(0).innerText()).replace(/\s+/g, ""),
          `${item.summary["ndcg@10"].observed}/${item.summary["ndcg@10"].expected}`,
        );
        for (const [index, key] of metrics.entries())
          assert.equal(
            await cells.nth(index + 1).innerText(),
            formatted(item.summary[key]),
          );
      }
      const hard = data.methodSummary.find(
        (item) => item.method === "bge-en-finetune",
      );
      assert.equal(formatted(hard.summary["ndcg@10"]), "0.7396 ± 0.0011");
      const values = hard.per_seed.map((run) => run.metrics["ndcg@10"]);
      const mean =
        values.reduce((sum, value) => sum + value, 0) / values.length;
      const sd = Math.sqrt(
        values.reduce((sum, value) => sum + (value - mean) ** 2, 0) /
          (values.length - 1),
      );
      assert.ok(Math.abs(mean - hard.summary["ndcg@10"].mean) < 1e-12);
      assert.ok(Math.abs(sd - hard.summary["ndcg@10"].sample_sd_ddof1) < 1e-12);
      const rows = page.locator(`${runTable} tbody tr`);
      assert.equal(await rows.count(), data.runs.length);
      for (const [index, run] of data.runs.entries()) {
        assert.ok(
          (await rows.nth(index).locator("th").innerText()).startsWith(
            run.label,
          ),
        );
        assert.equal(
          await rows.nth(index).locator("td").nth(3).innerText(),
          run.ndcgAt10 == null ? "—" : run.ndcgAt10.toFixed(3),
        );
      }
      const fallback = data.runs.filter(
        (run) => run.selectedCheckpointKind === "random-initialization",
      );
      assert.ok(
        fallback.length > 0,
        "The actual current run suite includes a documented initialization fallback",
      );
      for (const run of fallback) {
        assert.match(run.label, /初始化/);
        assert.equal(
          await rows.filter({ hasText: run.label }).count(),
          1,
          "The fallback label remains alongside its parameter-count annotation",
        );
      }
      await page
        .locator(".seed-summary")
        .getByText("从零方案（含初始化回退）", { exact: true })
        .waitFor();
      assert.match(
        await page.locator(".seed-summary").innerText(),
        /不是置信区间/,
      );
      await page.screenshot({
        path: new URL("real-desktop.png", directory).pathname.replace(
          /^\/(?:([A-Za-z]):)/,
          "$1:",
        ),
        fullPage: true,
      });
      await page.setViewportSize({ width: 390, height: 844 });
      await noOverflow(page);
      await page.screenshot({
        path: new URL("real-mobile.png", directory).pathname.replace(
          /^\/(?:([A-Za-z]):)/,
          "$1:",
        ),
        fullPage: true,
      });
      const serialized = JSON.stringify(data);
      await writeFile(
        new URL("real-response.json", directory),
        JSON.stringify(data, null, 2),
      );
      return {
        actualRunCount: data.runs.length,
        actualStatus: data.status,
        methods: 5,
        hardNdcg: mean,
        hardSampleSd: sd,
        renderedHard: "0.7396 ± 0.0011",
        initializationFallbackRunIds: fallback.map((run) => run.modelId),
        responseJsonSha256: createHash("sha256")
          .update(serialized)
          .digest("hex"),
        mobileViewport: 390,
      };
    },
  );

  await scenario(
    "UI fixture: completed zero remains zero; incomplete null stays dash; single baseline has no fake SD",
    "Explicit intercepted UI fixture only, not actual metrics",
    async (page) => {
      const state = { payload: fixture() };
      await installFixtures(page, state);
      await openExperiments(page);
      await page.getByText(state.payload.notice, { exact: true }).waitFor();
      assert.equal(
        await page
          .locator('[data-method="fixture-zero"] td')
          .nth(1)
          .innerText(),
        "0.0000 ± 0.0000",
      );
      assert.equal(
        await page
          .locator('[data-method="fixture-pending"] td')
          .nth(1)
          .innerText(),
        "—",
      );
      assert.equal(
        await page
          .locator('[data-method="fixture-single"] td')
          .nth(1)
          .innerText(),
        "0.0000",
      );
      const rows = page.locator(`${runTable} tbody tr`);
      assert.equal(await rows.nth(0).locator("td").nth(0).innerText(), "0.0%");
      assert.equal(await rows.nth(0).locator("td").nth(3).innerText(), "0.000");
      assert.equal(await rows.nth(1).locator("td").nth(0).innerText(), "—");
      assert.equal(await rows.nth(1).locator("td").nth(3).innerText(), "—");
      await page.setViewportSize({ width: 390, height: 844 });
      await noOverflow(page);
      assert.deepEqual(state.routeErrors, []);
      return { mobileViewport: 390, fixtureOnly: true };
    },
  );

  const malformed = [
    [
      "missing required metric",
      (data) => {
        delete data.methodSummary[0].summary["exact_mrr@10"];
      },
    ],
    [
      "observed exceeds declared seed count",
      (data) => {
        data.methodSummary[0].summary["ndcg@10"].observed = 4;
      },
    ],
    [
      "unfinished summary contains a numeric mean",
      (data) => {
        data.methodSummary[1].summary["ndcg@10"].mean = 0;
      },
    ],
  ];
  for (const [name, corrupt] of malformed) {
    await scenario(
      `UI fixture: reject ${name}, then retry a valid response`,
      "Explicit malformed HTTP200 UI fixture only; no backend failure",
      async (page) => {
        const state = { payload: fixture() };
        await installFixtures(page, state);
        await openExperiments(page);
        corrupt(state.payload);
        const before = state.requests.filter(
          (request) => request === "/experiments",
        ).length;
        await page
          .getByRole("button", { name: "刷新结果", exact: true })
          .click();
        const dialog = page.getByRole("alertdialog");
        await dialog.waitFor();
        assert.match(await dialog.innerText(), /服务返回了无法识别的内容/);
        assert.equal(
          await page.locator(".seed-summary-table").count(),
          0,
          "Malformed summary must not render as accepted results",
        );
        state.payload = fixture();
        await dialog.getByRole("button", { name: "重试", exact: true }).click();
        await dialog.waitFor({ state: "hidden" });
        await page.locator(".seed-summary-table tbody tr").nth(2).waitFor();
        assert.equal(
          await page
            .locator('[data-method="fixture-zero"] td')
            .nth(1)
            .innerText(),
          "0.0000 ± 0.0000",
        );
        assert.equal(
          state.requests.filter((request) => request === "/experiments")
            .length - before,
          2,
        );
        assert.deepEqual(state.routeErrors, []);
        return { fixtureOnly: true, retryRecovered: true };
      },
    );
  }
} catch (error) {
  failure = error;
} finally {
  await browser?.close();
  const report = {
    status: failure ? "failed" : "passed",
    checkedAt: new Date().toISOString(),
    baseUrl,
    scope:
      "One unmodified live development response/UI check plus separately identified UI fixtures; no training, model-quality measurement or performance benchmark.",
    results,
    ...(failure ? { error: failure.stack ?? String(failure) } : {}),
  };
  await mkdir(directory, { recursive: true });
  await writeFile(reportUrl, JSON.stringify(report, null, 2) + "\n", "utf8");
  console.log(
    JSON.stringify({
      status: report.status,
      checks: results.length,
      report: reportUrl.pathname,
    }),
  );
}
if (failure) throw failure;
